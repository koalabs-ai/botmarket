"""Tests for api.scripts.ingest.pypi_mcp — weekly PyPI download enrichment.

Network is never touched: `fetch`/`fetch_text` are injected fakes. This is
an enrichment pass over rows already in the DB (no PyPI search API), so
most tests go through an in-memory mcp_servers table.
"""

from __future__ import annotations

import sqlite3

import pytest

from api.scripts.ingest import base, pypi_mcp

_SCHEMA = """
CREATE TABLE mcp_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL, description TEXT,
    url TEXT, github_url TEXT, category TEXT, author TEXT,
    stars INTEGER DEFAULT 0, source TEXT, status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')), source_url TEXT, sources TEXT,
    canonical_key TEXT, ingested_at TEXT,
    license TEXT, language TEXT, forks INTEGER, downloads_weekly INTEGER,
    pushed_at TEXT, is_open INTEGER,
    install_kind TEXT, install_command TEXT
);
"""


@pytest.fixture()
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(_SCHEMA)
    yield db
    db.close()


# ---------------------------------------------------------------------------
# registry_candidates — rows mcp_registry.py already pinned to a pypi name
# ---------------------------------------------------------------------------

def test_registry_candidates_extracts_name_from_uvx_command(conn):
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, github_url, url, install_kind, install_command) "
        "VALUES ('Thing', 'mcp-registry-thing', 'https://github.com/a/thing', "
        "'https://thing.example', 'pypi', 'uvx thing-mcp-server')"
    )
    conn.commit()
    got = list(pypi_mcp.registry_candidates(conn))
    assert got == [{
        "package": "thing-mcp-server",
        "github_url": "https://github.com/a/thing",
        "url": "https://thing.example",
    }]


def test_registry_candidates_skips_non_uvx_or_missing_command(conn):
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, install_kind, install_command) "
        "VALUES ('A', 'a', 'pypi', NULL)"
    )
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, install_kind, install_command) "
        "VALUES ('B', 'b', 'pypi', 'npx -y something')"
    )
    conn.commit()
    assert list(pypi_mcp.registry_candidates(conn)) == []


def test_registry_candidates_ignores_non_pypi_rows(conn):
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, install_kind, install_command) "
        "VALUES ('C', 'c', 'npm', 'npx -y c')"
    )
    conn.commit()
    assert list(pypi_mcp.registry_candidates(conn)) == []


# ---------------------------------------------------------------------------
# github_candidates — Python repos without a downloads number yet
# ---------------------------------------------------------------------------

def test_github_candidates_filters_language_and_missing_downloads(conn):
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, language, github_url, downloads_weekly) "
        "VALUES ('Py', 'py', 'Python', 'https://github.com/a/py', NULL)"
    )
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, language, github_url, downloads_weekly) "
        "VALUES ('PyDone', 'py-done', 'Python', 'https://github.com/a/py-done', 500)"
    )
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, language, github_url) "
        "VALUES ('Ts', 'ts', 'TypeScript', 'https://github.com/a/ts')"
    )
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, language) VALUES ('NoRepo', 'no-repo', 'Python')"
    )
    conn.commit()
    got = list(pypi_mcp.github_candidates(conn))
    assert got == [{"github_url": "https://github.com/a/py"}]


def test_github_candidates_respects_scan_limit(conn):
    for i in range(3):
        conn.execute(
            "INSERT INTO mcp_servers (name, slug, language, github_url) "
            "VALUES (?, ?, 'Python', ?)",
            (f"Py{i}", f"py{i}", f"https://github.com/a/py{i}"),
        )
    conn.commit()
    got = list(pypi_mcp.github_candidates(conn, scan_limit=2))
    assert len(got) == 2


# ---------------------------------------------------------------------------
# fetch_pyproject_name — tomllib + regex fallback over raw.githubusercontent.com
# ---------------------------------------------------------------------------

def test_fetch_pyproject_name_from_valid_toml():
    def fetch_text(url):
        assert url == "https://raw.githubusercontent.com/a/thing/main/pyproject.toml"
        return '[project]\nname = "thing-mcp-server"\nversion = "0.1.0"\n'

    got = pypi_mcp.fetch_pyproject_name("https://github.com/a/thing", fetch_text=fetch_text)
    assert got == "thing-mcp-server"


def test_fetch_pyproject_name_falls_back_to_master():
    calls = []

    def fetch_text(url):
        calls.append(url)
        if url.endswith("/main/pyproject.toml"):
            return None
        return '[project]\nname = "thing2"\n'

    got = pypi_mcp.fetch_pyproject_name("https://github.com/a/thing", fetch_text=fetch_text)
    assert got == "thing2"
    assert calls == [
        "https://raw.githubusercontent.com/a/thing/main/pyproject.toml",
        "https://raw.githubusercontent.com/a/thing/master/pyproject.toml",
    ]


def test_fetch_pyproject_name_regex_fallback_on_unparseable_toml():
    # Malformed TOML (duplicate key) still has a name= line a human/CI tool
    # could read; the regex fallback recovers it rather than giving up.
    text = 'name = "weird"\nname = "weird-again"\n[project]\n'

    got = pypi_mcp.fetch_pyproject_name("https://github.com/a/thing", fetch_text=lambda u: text)
    assert got in ("weird", "weird-again")


def test_fetch_pyproject_name_none_when_no_pyproject_or_bad_url():
    assert pypi_mcp.fetch_pyproject_name("https://github.com/a/thing", fetch_text=lambda u: None) is None
    assert pypi_mcp.fetch_pyproject_name("not-a-github-url", fetch_text=lambda u: "irrelevant") is None


def test_fetch_pyproject_name_no_project_table_returns_none():
    got = pypi_mcp.fetch_pyproject_name(
        "https://github.com/a/thing", fetch_text=lambda u: "[tool.other]\nfoo = 1\n"
    )
    assert got is None


# ---------------------------------------------------------------------------
# fetch_downloads_weekly
# ---------------------------------------------------------------------------

def test_fetch_downloads_weekly_parses_last_week():
    def fetch(url):
        assert url == "https://pypistats.org/api/packages/thing-mcp/recent"
        return {"data": {"last_day": 10, "last_week": 123, "last_month": 400}}

    assert pypi_mcp.fetch_downloads_weekly("thing-mcp", fetch=fetch) == 123


def test_fetch_downloads_weekly_handles_failure_gracefully():
    def boom(url):
        raise RuntimeError("404 not found")

    assert pypi_mcp.fetch_downloads_weekly("nope", fetch=boom) is None


def test_fetch_downloads_weekly_handles_malformed_response():
    assert pypi_mcp.fetch_downloads_weekly("x", fetch=lambda u: ["not", "a", "dict"]) is None
    assert pypi_mcp.fetch_downloads_weekly("x", fetch=lambda u: {"data": {}}) is None


# ---------------------------------------------------------------------------
# map_candidate
# ---------------------------------------------------------------------------

def test_map_candidate_basic():
    item = pypi_mcp.map_candidate(
        {"package": "thing-mcp", "github_url": "https://github.com/a/thing",
         "url": "https://thing.example"},
        downloads_weekly=99,
    )
    assert item == {
        "name": "thing-mcp",
        "slug": "pypi-thing-mcp",
        "url": "https://thing.example",
        "github_url": "https://github.com/a/thing",
        "downloads_weekly": 99,
        "source": "pypi",
        "source_url": "https://pypistats.org/api/packages/thing-mcp/recent",
    }


def test_map_candidate_defaults_url_to_pypi_project_page():
    item = pypi_mcp.map_candidate({"package": "thing-mcp"}, downloads_weekly=None)
    assert item is not None
    assert item["url"] == "https://pypi.org/project/thing-mcp/"
    assert item["github_url"] is None


def test_map_candidate_no_package_returns_none():
    assert pypi_mcp.map_candidate({}, downloads_weekly=1) is None


# ---------------------------------------------------------------------------
# scrape() — combines both candidate sources, dedupes, respects limit
# ---------------------------------------------------------------------------

def test_scrape_combines_registry_and_github_candidates_and_dedupes(conn):
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, github_url, install_kind, install_command) "
        "VALUES ('Thing', 'mcp-registry-thing', 'https://github.com/a/thing', "
        "'pypi', 'uvx thing-mcp')"
    )
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, language, github_url) "
        "VALUES ('Other', 'other', 'Python', 'https://github.com/b/other')"
    )
    # Same package name as the registry row — must be deduped, not double-counted.
    conn.execute(
        "INSERT INTO mcp_servers (name, slug, language, github_url) "
        "VALUES ('ThingAgain', 'thing-again', 'Python', 'https://github.com/a/thing-again')"
    )
    conn.commit()

    def fetch_text(url):
        if "/b/other/" in url:
            return '[project]\nname = "other-mcp"\n'
        if "/a/thing-again/" in url:
            return '[project]\nname = "thing-mcp"\n'  # collides with the registry candidate
        return None

    downloads = {"thing-mcp": 10, "other-mcp": 20}

    items = list(pypi_mcp.scrape(
        conn=conn, fetch_text=fetch_text, sleep=lambda s: None,
        fetch_downloads_fn=lambda pkg: downloads.get(pkg),
    ))
    names = {item["name"] for item in items}
    assert names == {"thing-mcp", "other-mcp"}
    assert len(items) == 2  # deduped: thing-mcp only yielded once


def test_scrape_limit_stops_early(conn):
    for i in range(3):
        conn.execute(
            "INSERT INTO mcp_servers (name, slug, install_kind, install_command) "
            "VALUES (?, ?, 'pypi', ?)",
            (f"Pkg{i}", f"pkg{i}", f"uvx pkg{i}"),
        )
    conn.commit()
    items = list(pypi_mcp.scrape(conn=conn, limit=1, sleep=lambda s: None,
                                  fetch_downloads_fn=lambda pkg: None))
    assert len(items) == 1


def test_scrape_opens_and_closes_its_own_connection_when_none_given(monkeypatch):
    closed = []

    class FakeConn:
        def execute(self, *a, **kw):
            class _Cur:
                def fetchall(self):
                    return []
            return _Cur()

        def close(self):
            closed.append(True)

    monkeypatch.setattr(pypi_mcp, "get_db", lambda: FakeConn())
    items = list(pypi_mcp.scrape(sleep=lambda s: None, fetch_downloads_fn=lambda pkg: None))
    assert items == []
    assert closed == [True]


# ---------------------------------------------------------------------------
# upsert merge: pypi is a secondary source — fill-only on downloads_weekly
# ---------------------------------------------------------------------------

def test_upsert_fills_downloads_weekly_only_when_empty(conn):
    gh_row = {"name": "Thing", "slug": "thing", "source": "github",
              "github_url": "https://github.com/a/thing", "downloads_weekly": None}
    base.upsert_item(conn, "mcp_servers", dict(gh_row))

    pypi_item = pypi_mcp.map_candidate(
        {"package": "thing-mcp", "github_url": "https://github.com/a/thing"},
        downloads_weekly=321,
    )
    assert pypi_item is not None
    base.upsert_item(conn, "mcp_servers", dict(pypi_item))

    got = conn.execute("SELECT downloads_weekly FROM mcp_servers WHERE slug='thing'").fetchone()
    assert got["downloads_weekly"] == 321


def test_upsert_never_overwrites_existing_downloads_weekly(conn):
    gh_row = {"name": "Thing", "slug": "thing", "source": "npm",
              "github_url": "https://github.com/a/thing", "downloads_weekly": 5000}
    base.upsert_item(conn, "mcp_servers", dict(gh_row))

    pypi_item = pypi_mcp.map_candidate(
        {"package": "thing-mcp", "github_url": "https://github.com/a/thing"},
        downloads_weekly=1,
    )
    assert pypi_item is not None
    base.upsert_item(conn, "mcp_servers", dict(pypi_item))

    got = conn.execute("SELECT downloads_weekly FROM mcp_servers WHERE slug='thing'").fetchone()
    assert got["downloads_weekly"] == 5000
