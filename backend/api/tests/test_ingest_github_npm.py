"""Tests for api.scripts.ingest.github_repos and npm_mcp — the two primary,
independent-discovery sources added 2026-10-08 (open-sources rebuild): no
third-party catalog is used as a seed list for either.

Network is never touched: `fetch=fake` injects fixtures. The rate-limit
sleep path in github_repos is exercised against a minimal fake httpx
Response via monkeypatch, not a real socket.
"""

from __future__ import annotations

import sqlite3
from datetime import date

import httpx
import pytest

from api.scripts.ingest import base, github_repos, npm_mcp

# ---------------------------------------------------------------------------
# github_repos: mapping
# ---------------------------------------------------------------------------

REPO_OK = {
    "id": 1, "full_name": "acme/mcp-thing", "name": "mcp-thing",
    "html_url": "https://github.com/acme/mcp-thing",
    "description": "An MCP server for Acme.",
    "owner": {"login": "acme"}, "stargazers_count": 42, "forks_count": 7,
    "license": {"spdx_id": "MIT"}, "language": "TypeScript",
    "topics": ["mcp-server", "acme"], "pushed_at": "2026-09-01T00:00:00Z",
    "fork": False, "archived": False,
}


def test_map_repo_mcp_table():
    item = github_repos.map_repo(REPO_OK, table="mcp_servers")
    assert item is not None
    assert item["slug"] == "github-acme-mcp-thing"
    assert item["url"] == item["github_url"] == "https://github.com/acme/mcp-thing"
    assert item["stars"] == 42 and item["forks"] == 7
    assert item["license"] == "MIT" and item["language"] == "TypeScript"
    assert item["is_open"] == 1
    assert item["tags"] == "mcp-server,acme"
    assert item["pushed_at"] == "2026-09-01T00:00:00Z"
    assert item["source"] == "github"
    assert item["category"]  # categorize() always returns something


def test_map_repo_skips_forks_and_archived():
    assert github_repos.map_repo({**REPO_OK, "fork": True}, table="mcp_servers") is None
    assert github_repos.map_repo({**REPO_OK, "archived": True}, table="mcp_servers") is None


def test_map_repo_no_license_is_open_zero():
    item = github_repos.map_repo({**REPO_OK, "license": {"spdx_id": "NOASSERTION"}},
                                  table="mcp_servers")
    assert item is not None
    assert item["license"] is None and item["is_open"] == 0
    item2 = github_repos.map_repo({**REPO_OK, "license": None}, table="mcp_servers")
    assert item2 is not None and item2["is_open"] == 0


def test_map_repo_skills_and_agents_tables():
    skill_item = github_repos.map_repo(REPO_OK, table="skills")
    assert skill_item is not None and "category" not in skill_item
    agent_item = github_repos.map_repo(REPO_OK, table="agents")
    # a GitHub repo has no agent-card.json: it's a project to run, not an
    # A2A endpoint to call (see github_repos.py:map_repo).
    assert agent_item is not None and agent_item["protocol"] == "web"


def test_mentions_gate():
    needles = ("model context protocol", "mcp server", "mcp-server")
    assert github_repos._mentions(
        {"name": "x", "description": "An MCP server.", "topics": []}, needles)
    assert not github_repos._mentions(
        {"name": "MCP", "description": "Minecraft Mod Coder Pack tools.",
         "topics": ["minecraft"]}, needles)


# ---------------------------------------------------------------------------
# github_repos: query building + bisection
# ---------------------------------------------------------------------------

def test_build_full_queries_covers_topics_gated_and_keywords():
    cfg = github_repos.PROFILES["mcp"]
    queries = github_repos.build_full_queries(cfg)
    plain = [q for q, needles, stars in queries if needles is None and stars is None]
    gated = [(q, needles) for q, needles, stars in queries if needles is not None]
    assert any("topic:mcp-server" in q for q in plain)
    assert any('"mcp server" in:name,description' in q for q in plain)
    assert len(gated) == 1 and "topic:mcp" in gated[0][0]


def test_bisect_window_splits_when_over_cap():
    calls = []

    def fetch(query, page):
        calls.append((query, page))
        if "2008-01-01..2017-07-02" in query:
            return {"total_count": 1500, "items": []}
        if "2017-07-03..2026-" in query or "2017-07-03" in query:
            return {"total_count": 1, "items": [REPO_OK]}
        return {"total_count": 1, "items": [REPO_OK]}

    items = list(github_repos.bisect_window(
        "topic:mcp-server fork:false archived:false",
        date(2008, 1, 1), date(2017, 7, 4), fetch))
    # the >1000 half got bisected further (not returned directly); the
    # <=1000 half's single item came straight through.
    assert len(items) >= 1
    assert any(q.count("created:") == 1 for q, _p in calls)


def test_bisect_window_single_day_floor_takes_capped_results(capsys):
    def fetch(query, page):
        return {"total_count": 2500, "items": [REPO_OK] * 100}

    d = date(2026, 1, 1)
    items = list(github_repos.bisect_window("topic:mcp-server", d, d, fetch))
    # start == end: recursion floor, pages capped at MAX_RESULTS_PER_QUERY
    assert len(items) == github_repos.MAX_RESULTS_PER_QUERY
    assert "exceeded" in capsys.readouterr().err  # same cap-truncation warning as iter_incremental


def test_iter_incremental_pages_without_bisecting():
    pages = {
        1: {"total_count": 150, "items": [REPO_OK] * 100},
        2: {"total_count": 150, "items": [REPO_OK] * 50},
    }

    def fetch(query, page):
        assert "pushed:>=2026-10-01" in query
        return pages[page]

    items = list(github_repos.iter_incremental(
        "topic:mcp-server", date(2026, 10, 1), fetch))
    assert len(items) == 150


# ---------------------------------------------------------------------------
# github_repos: end-to-end scrape() — dedup, gating, min_stars
# ---------------------------------------------------------------------------

def test_scrape_dedupes_across_queries_and_applies_gates(monkeypatch):
    noisy_mcp_topic_repo = {**REPO_OK, "id": 99, "full_name": "mc/mod-coder-pack",
                            "html_url": "https://github.com/mc/mod-coder-pack",
                            "name": "mod-coder-pack", "description": "Minecraft modding.",
                            "topics": ["minecraft"]}

    def fetch(query, page):
        if "topic:mcp-server" in query:
            return {"total_count": 1, "items": [REPO_OK]}
        if "topic:mcp " in query or query.strip().startswith("topic:mcp "):
            # gated topic: one real MCP repo (dup of REPO_OK) + one noise repo
            return {"total_count": 2, "items": [REPO_OK, noisy_mcp_topic_repo]}
        if "in:name,description" in query:
            return {"total_count": 1, "items": [REPO_OK]}
        return {"total_count": 0, "items": []}

    items = list(github_repos.scrape(profile="mcp", since="2026-10-01", fetch=fetch))
    names = [i["slug"] for i in items]
    assert names.count("github-acme-mcp-thing") == 1  # deduped across 3 queries
    assert "github-mc-mod-coder-pack" not in names      # gated out (no MCP mention)


def test_scrape_agents_min_stars_topic_filters_low_stars():
    low_star_repo = {**REPO_OK, "id": 5, "full_name": "x/low-star-agent",
                     "html_url": "https://github.com/x/low-star-agent",
                     "name": "low-star-agent", "stargazers_count": 3}
    high_star_repo = {**REPO_OK, "id": 6, "full_name": "x/high-star-agent",
                      "html_url": "https://github.com/x/high-star-agent",
                      "name": "high-star-agent", "stargazers_count": 500}

    def fetch(query, page):
        if "topic:ai-agent" in query:
            return {"total_count": 2, "items": [low_star_repo, high_star_repo]}
        return {"total_count": 0, "items": []}

    items = list(github_repos.scrape(profile="agents", since="2026-10-01", fetch=fetch))
    slugs = [i["slug"] for i in items]
    assert "github-x-high-star-agent" in slugs
    assert "github-x-low-star-agent" not in slugs


def test_scrape_limit_stops_early():
    def fetch(query, page):
        return {"total_count": 3,
                "items": [{**REPO_OK, "id": n, "full_name": f"a/r{n}",
                          "html_url": f"https://github.com/a/r{n}"} for n in range(3)]}

    items = list(github_repos.scrape(profile="skills", since="2026-10-01",
                                     limit=1, fetch=fetch))
    assert len(items) == 1


# ---------------------------------------------------------------------------
# github_repos: rate limiting (fake httpx response, no network)
# ---------------------------------------------------------------------------

class _FakeResponse:
    def __init__(self, status_code=200, headers=None, body=None):
        self.status_code = status_code
        self.headers = headers or {}
        self._body = body or {"total_count": 0, "items": []}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"status {self.status_code}", request=None, response=self
            )


def test_request_with_rate_limit_sleeps_on_exhausted_primary_limit(monkeypatch):
    calls = {"get": 0}
    sleeps = []

    def fake_get(self, url, params=None, headers=None):
        calls["get"] += 1
        if calls["get"] == 1:
            return _FakeResponse(200, {"X-RateLimit-Remaining": "0",
                                       "X-RateLimit-Reset": str(int(__import__("time").time()) + 5)})
        return _FakeResponse(200, {"X-RateLimit-Remaining": "10"})

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    resp = github_repos.request_with_rate_limit(
        "topic:mcp-server", 1, sleep=lambda s: sleeps.append(s))
    assert resp.status_code == 200
    assert len(sleeps) == 1 and sleeps[0] > 0


def test_request_with_rate_limit_retries_after_secondary_limit(monkeypatch):
    calls = {"get": 0}
    sleeps = []

    def fake_get(self, url, params=None, headers=None):
        calls["get"] += 1
        if calls["get"] == 1:
            return _FakeResponse(403, {"Retry-After": "2"})
        return _FakeResponse(200, {})

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    resp = github_repos.request_with_rate_limit(
        "topic:mcp-server", 1, sleep=lambda s: sleeps.append(s))
    assert resp.status_code == 200
    assert sleeps == [3.0]
    assert calls["get"] == 2


# ---------------------------------------------------------------------------
# base.fetch_json: 429 back-off with Retry-After (npm_mcp died here 15-nov,
# offset=7750 — api.npmjs.org's downloads endpoint has no documented limit
# but does send 429 under sustained per-package calls)
# ---------------------------------------------------------------------------

def test_fetch_json_retries_429_honoring_retry_after(monkeypatch):
    calls = {"get": 0}
    sleeps = []

    def fake_get(self, url, headers=None):
        calls["get"] += 1
        if calls["get"] == 1:
            return _FakeResponse(429, {"Retry-After": "7"})
        return _FakeResponse(200, body={"ok": True})

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    result = base.fetch_json("https://example.test/x", sleep=lambda s: sleeps.append(s))
    assert result == {"ok": True}
    assert sleeps == [7.0]
    assert calls["get"] == 2


def test_fetch_json_429_falls_back_to_exponential_backoff_without_header(monkeypatch):
    calls = {"get": 0}
    sleeps = []

    def fake_get(self, url, headers=None):
        calls["get"] += 1
        if calls["get"] <= 2:
            return _FakeResponse(429, {})
        return _FakeResponse(200, body={"ok": True})

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    result = base.fetch_json("https://example.test/x", sleep=lambda s: sleeps.append(s))
    assert result == {"ok": True}
    assert sleeps == [1.0, 2.0]
    assert calls["get"] == 3


def test_fetch_json_429_retry_budget_is_bounded(monkeypatch):
    calls = {"get": 0}

    def fake_get(self, url, headers=None):
        calls["get"] += 1
        return _FakeResponse(429, {"Retry-After": "0"})

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    with pytest.raises(RuntimeError, match="fetch_json failed"):
        base.fetch_json(
            "https://example.test/x", retries=0, max_429_retries=3,
            sleep=lambda s: None,
        )
    # 3 x402-style 429 waits, then the 4th response (still 429) falls
    # through to raise_for_status() and is treated as the final failure.
    assert calls["get"] == 4


# ---------------------------------------------------------------------------
# npm_mcp: mapping + github url normalization
# ---------------------------------------------------------------------------

NPM_PKG = {
    "package": {
        "name": "mcp-thing", "version": "1.2.3",
        "description": "An MCP server for Acme.",
        "links": {"npm": "https://www.npmjs.com/package/mcp-thing",
                  "repository": "git+https://github.com/acme/mcp-thing.git"},
        "publisher": {"username": "acmedev"},
        "license": "MIT", "date": "2026-09-01T00:00:00.000Z",
    },
}


def test_map_package_basic():
    item = npm_mcp.map_package(NPM_PKG, downloads_weekly=1234)
    assert item is not None
    assert item["slug"] == "npm-mcp-thing"
    assert item["github_url"] == "https://github.com/acme/mcp-thing"
    assert item["url"] == "https://www.npmjs.com/package/mcp-thing"
    assert item["author"] == "acmedev"
    assert item["license"] == "MIT"
    assert item["downloads_weekly"] == 1234
    assert item["install_command"] == "npx mcp-thing@1.2.3"
    assert item["source"] == "npm"
    assert "stars" not in item  # npm has no stars; left for GitHub to merge in


@pytest.mark.parametrize("repo_field,expected", [
    ("git+https://github.com/acme/mcp-thing.git", "https://github.com/acme/mcp-thing"),
    ("git://github.com/acme/mcp-thing.git", "https://github.com/acme/mcp-thing"),
    ("https://github.com/acme/mcp-thing", "https://github.com/acme/mcp-thing"),
    ("github:acme/mcp-thing", "https://github.com/acme/mcp-thing"),
    ("acme/mcp-thing", "https://github.com/acme/mcp-thing"),  # bare shorthand
    (None, None),
    ("https://gitlab.com/acme/mcp-thing", None),
    ("bitbucket:acme/mcp-thing", None),
])
def test_github_url_normalization(repo_field, expected):
    assert npm_mcp._github_url(repo_field) == expected


def test_map_package_no_name_returns_none():
    assert npm_mcp.map_package({"package": {}}) is None


def test_map_package_keywords_become_tags():
    pkg = {"package": {**NPM_PKG["package"], "keywords": ["MCP-Server", "Travel"]}}
    item = npm_mcp.map_package(pkg)
    assert item is not None
    assert item["tags"] == "mcp-server,travel"


def test_map_package_no_keywords_leaves_tags_none():
    item = npm_mcp.map_package(NPM_PKG)
    assert item is not None
    assert item["tags"] is None


def test_fetch_downloads_handles_failure_gracefully():
    def boom(url):
        raise RuntimeError("404")
    assert npm_mcp.fetch_downloads("nope", fetch=boom) is None

    def ok(url):
        return {"downloads": 42}
    assert npm_mcp.fetch_downloads("mcp-thing", fetch=ok) == 42


# ---------------------------------------------------------------------------
# npm_mcp: scrape() — keyword gating + dedup
# ---------------------------------------------------------------------------

def test_scrape_gates_bare_mcp_keyword_and_dedupes():
    unrelated = {"package": {"name": "mcp-utils-unrelated",
                             "description": "Minecraft Coder Pack helper scripts."}}

    def fetch(url):
        if "keywords:mcp-server" in url:
            return {"total": 1, "objects": [NPM_PKG]}
        if "keywords:modelcontextprotocol" in url:
            return {"total": 1, "objects": [NPM_PKG]}  # same pkg again -> dedup
        if "keywords:mcp&" in url or url.endswith("keywords:mcp"):
            return {"total": 1, "objects": [unrelated]}
        return {"total": 0, "objects": []}

    items = list(npm_mcp.scrape(fetch=fetch, with_downloads=False))
    names = [i["name"] for i in items]
    assert names.count("mcp-thing") == 1
    assert "mcp-utils-unrelated" not in names  # gated: no MCP mention


def test_scrape_limit_and_downloads_toggle():
    def fetch(url):
        if "keywords:mcp-server" in url:
            return {"total": 1, "objects": [NPM_PKG]}
        return {"total": 0, "objects": []}

    items = list(npm_mcp.scrape(fetch=fetch, with_downloads=False, limit=1))
    assert len(items) == 1
    assert items[0]["downloads_weekly"] is None


# ---------------------------------------------------------------------------
# base.py: freshness-field upsert rules (primary overwrite, stars MAX)
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE mcp_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL, description TEXT,
    url TEXT, github_url TEXT, category TEXT, author TEXT,
    stars INTEGER DEFAULT 0, source TEXT, status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')), source_url TEXT, sources TEXT,
    canonical_key TEXT, ingested_at TEXT,
    license TEXT, language TEXT, forks INTEGER, downloads_weekly INTEGER,
    pushed_at TEXT, is_open INTEGER
);
"""


@pytest.fixture()
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(_SCHEMA)
    yield db
    db.close()


def test_primary_source_overwrites_freshness_fields_even_if_set(conn):
    # Same canonical_key (github_url) as the later GitHub update, simulating
    # a row a secondary source already matched to this GitHub repo.
    row = {"name": "Thing", "slug": "thing", "source": "mcp.so",
           "url": "https://github.com/a/thing", "license": "Apache-2.0",
           "language": "Python", "pushed_at": "2026-01-01T00:00:00Z"}
    assert base.upsert_item(conn, "mcp_servers", dict(row)) == "inserted"

    gh_update = {"name": "Thing", "slug": "thing-gh", "source": "github",
                "github_url": "https://github.com/a/thing", "url": "https://github.com/a/thing",
                "license": "MIT", "language": "TypeScript", "forks": 3,
                "pushed_at": "2026-09-01T00:00:00Z", "is_open": 1, "stars": 10}
    assert base.upsert_item(conn, "mcp_servers", dict(gh_update)) == "updated"
    got = conn.execute("SELECT * FROM mcp_servers WHERE slug='thing'").fetchone()
    assert got["license"] == "MIT" and got["language"] == "TypeScript"
    assert got["forks"] == 3 and got["is_open"] == 1
    assert got["pushed_at"] == "2026-09-01T00:00:00Z"
    assert got["stars"] == 10


def test_npm_primary_update_never_clobbers_github_established_is_open(conn):
    """Both github and npm are PRIMARY_SOURCES, but npm never actually
    carries a real `is_open` (map_package always emits None — see its
    docstring) — this pins that an npm re-run can't accidentally flip a
    license-backed is_open=1 GitHub already set, since `val in (None, "")`
    in upsert_item skips a None value entirely regardless of source."""
    gh_row = {"name": "Thing", "slug": "thing", "source": "github",
             "github_url": "https://github.com/a/thing", "license": "MIT",
             "is_open": 1}
    base.upsert_item(conn, "mcp_servers", dict(gh_row))

    npm_update = npm_mcp.map_package(NPM_PKG)
    assert npm_update is not None
    npm_update["github_url"] = "https://github.com/a/thing"
    npm_update["url"] = "https://github.com/a/thing"
    base.upsert_item(conn, "mcp_servers", dict(npm_update))

    got = conn.execute("SELECT is_open, license FROM mcp_servers WHERE slug='thing'").fetchone()
    assert got["is_open"] == 1 and got["license"] == "MIT"


def test_non_primary_source_only_fills_empty_freshness_fields(conn):
    row = {"name": "Thing", "slug": "thing", "source": "github",
           "github_url": "https://github.com/a/thing", "license": "MIT",
           "language": "TypeScript"}
    base.upsert_item(conn, "mcp_servers", dict(row))

    mcpso_update = {"name": "Thing", "slug": "thing2", "source": "mcp.so",
                   "url": "https://github.com/a/thing",
                   "license": "Apache-2.0", "language": "Python",
                   "forks": 99}
    base.upsert_item(conn, "mcp_servers", dict(mcpso_update))
    got = conn.execute("SELECT * FROM mcp_servers WHERE slug='thing'").fetchone()
    # github's values survive untouched...
    assert got["license"] == "MIT" and got["language"] == "TypeScript"
    # ...but a field GitHub never set (forks) gets filled by the secondary source
    assert got["forks"] == 99
