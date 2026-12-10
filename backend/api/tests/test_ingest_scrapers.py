"""Tests for api.scripts.ingest — framework + F1 scrapers.

Each scraper is tested against a small hand-written fixture that mirrors the
real API shape verified live on 2026-08-01 (see module docstrings). Network
is never touched: ``scrape(..., fetch=fake)`` injects the fixture.

The framework tests run against a throwaway SQLite DB carrying the
provenance columns from migrate_v3_provenance (source_url, sources,
canonical_key, ingested_at).
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from api.scripts.ingest import (
    agents_a2a,
    apis_guru,
    base,
    cline_mcp,
    docker_mcp,
    git_skills,
    mcp_registry,
)

_SCHEMA = """
CREATE TABLE mcp_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    github_url TEXT,
    category TEXT DEFAULT 'general',
    author TEXT,
    stars INTEGER DEFAULT 0,
    source TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')),
    source_url TEXT,
    sources TEXT,
    canonical_key TEXT,
    ingested_at TEXT
);
CREATE TABLE tools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    category TEXT,
    type TEXT,
    pricing TEXT,
    stars INTEGER DEFAULT 0,
    source TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')),
    source_url TEXT,
    sources TEXT,
    canonical_key TEXT,
    ingested_at TEXT
);
CREATE TABLE agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    icon_url TEXT,
    category TEXT DEFAULT 'general',
    protocol TEXT DEFAULT 'a2a',
    version TEXT,
    provider_name TEXT,
    provider_url TEXT,
    agent_card TEXT,
    skills_count INTEGER DEFAULT 0,
    is_verified INTEGER DEFAULT 0,
    status TEXT DEFAULT 'active',
    source TEXT,
    registered_at TEXT DEFAULT (datetime('now')),
    source_url TEXT,
    sources TEXT,
    canonical_key TEXT,
    ingested_at TEXT
);
CREATE TABLE skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id INTEGER,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    tags TEXT,
    url TEXT,
    source TEXT,
    source_url TEXT,
    stars INTEGER DEFAULT 0,
    canonical_key TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);
"""

# --- Fixtures mirroring real shapes (verified live 2026-08-01) --------------

REGISTRY_PAGE1 = {
    "servers": [
        {"server": {
            "name": "ac.tandem/docs-mcp",
            "title": "Tandem Docs MCP",
            "description": "Remote MCP server for Tandem docs and setup help.",
            "version": "0.3.2",
            "repository": {"url": "https://github.com/frumu-ai/tandem",
                           "source": "github"},
            "websiteUrl": "https://tandem.ac/docs-mcp",
            "remotes": [{"type": "streamable-http",
                         "url": "https://tandem.ac/mcp"}],
        }, "_meta": {}},
        {"server": {
            "name": "ac.inference.sh/mcp",
            "description": "run any ai model. compose agents.",
            "version": "2.0.1",
            "remotes": [{"type": "streamable-http",
                         "url": "https://api.inference.sh/mcp"}],
        }, "_meta": {}},
    ],
    "metadata": {"nextCursor": "cursor-2", "count": 2},
}
REGISTRY_PAGE2 = {
    "servers": [
        {"server": {
            "name": "io.github.postmanlabs/postman-mcp-server",
            "description": "Manage Postman workspaces and collections.",
            "version": "1.0.0",
            "repository": {
                "url": "https://github.com/postmanlabs/postman-mcp-server",
                "source": "github"},
        }, "_meta": {}},
    ],
    "metadata": {"count": 1},  # no nextCursor -> last page
}

DOCKER_PAGE1 = {
    "count": 3,
    "next": "https://hub.docker.com/v2/repositories/mcp/?page=2&page_size=100",
    "previous": None,
    "results": [
        {"name": "fetch", "namespace": "mcp", "is_private": False,
         "description": "Fetches a URL and extracts markdown",
         "star_count": 58, "pull_count": 1732702},
        {"name": "secret-internal", "namespace": "mcp", "is_private": True,
         "description": "should be skipped", "star_count": 0, "pull_count": 5},
    ],
}
DOCKER_PAGE2 = {
    "count": 3,
    "next": None,
    "previous": "https://hub.docker.com/v2/repositories/mcp/?page_size=100",
    "results": [
        {"name": "git", "namespace": "mcp", "is_private": False,
         "description": "Git repository interaction and automation.",
         "star_count": 30, "pull_count": 137211},
    ],
}

CLINE_PAGE = [
    {"mcpId": "github.com/postmanlabs/postman-mcp-server",
     "githubUrl": "https://github.com/postmanlabs/postman-mcp-server",
     "name": "Postman API Tools", "author": "postmanlabs",
     "description": "Manage Postman workspaces, collections and API testing.",
     "category": "developer-tools", "tags": ["api-management"],
     "logoUrl": "https://postman.com/logo.png",
     "readmeContent": "# huge, ignored"},
    {"mcpId": "", "githubUrl": "", "name": "Broken Entry",
     "author": "nobody", "description": "no github url -> skipped"},
]

APIS_GURU_PAGE = {
    "1forge.com": {
        "preferred": "0.0.1",
        "versions": {"0.0.1": {
            "info": {"title": "1Forge Finance APIs",
                     "description": "Stock and Forex Data and Realtime Quotes",
                     "x-providerName": "1forge.com",
                     "x-apisguru-categories": ["financial"]},
            "swaggerUrl": "https://api.apis.guru/v2/specs/1forge.com/0.0.1/swagger.json",
            "openapiVer": "2.0"}}},
    "adgereso.com": {
        "preferred": "1.0.0",
        "versions": {"1.0.0": {
            "info": {"title": "Payments API",
                     "description": "Stripe-like payment processing API",
                     "x-providerName": "adgereso.com"},
            "openapiUrl": "https://api.apis.guru/v2/specs/adgereso.com/1.0.0/openapi.json"}}},
}


@pytest.fixture()
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(_SCHEMA)
    yield db
    db.close()


def _fake_fetch(pages: dict[str, object]):
    def fetch(url: str, **_kw):
        assert url in pages, f"unexpected fetch: {url}"
        return pages[url]
    return fetch


# --- categorize --------------------------------------------------------------


def test_categorize_keyword_hits():
    assert base.categorize("Postgres MCP", "run SQL queries") == "database"
    assert base.categorize("GitHub tools", "manage pull requests") == "version-control"
    assert base.categorize("Stripe Payments", "payment processing") == "finance"
    assert base.categorize("Figma bridge", "design system sync") == "design"


def test_categorize_fallback_general():
    assert base.categorize("Zzz", "nothing matching anything") == "general"
    assert base.categorize(None, None) == "general"


# --- upsert_item framework ---------------------------------------------------


def test_upsert_insert_sets_provenance(conn):
    item = {
        "name": "Tandem Docs MCP", "slug": "ac-tandem-docs-mcp",
        "description": "docs", "url": "https://tandem.ac/docs-mcp",
        "github_url": "https://github.com/frumu-ai/tandem",
        "category": "general", "stars": 0,
        "source": "mcp-registry", "source_url": mcp_registry.BASE,
    }
    assert base.upsert_item(conn, "mcp_servers", item) == "inserted"
    row = conn.execute("SELECT * FROM mcp_servers").fetchone()
    assert row["source"] == "mcp-registry"
    assert row["source_url"] == mcp_registry.BASE
    assert json.loads(row["sources"]) == ["mcp-registry"]
    assert row["canonical_key"] == "frumu-ai/tandem"  # github preferred
    assert row["ingested_at"]


def test_upsert_second_source_merges_without_overwriting(conn):
    cline_item = cline_mcp.map_entry(CLINE_PAGE[0])
    registry_item = mcp_registry.map_server(REGISTRY_PAGE2["servers"][0])
    assert base.upsert_item(conn, "mcp_servers", cline_item) == "inserted"
    assert base.upsert_item(conn, "mcp_servers", registry_item) == "updated"
    rows = conn.execute("SELECT * FROM mcp_servers").fetchall()
    assert len(rows) == 1  # same canonical_key -> same row, no dupe
    row = rows[0]
    assert row["source"] == "cline"  # first label wins, never overwritten
    # a secondary source never overwrites the origin's text
    assert row["description"] == cline_item["description"]
    assert json.loads(row["sources"]) == ["cline", "mcp-registry"]


def test_upsert_rerun_is_idempotent(conn):
    item = cline_mcp.map_entry(CLINE_PAGE[0])
    assert base.upsert_item(conn, "mcp_servers", item) == "inserted"
    assert base.upsert_item(conn, "mcp_servers", item) == "skipped"


def test_upsert_stars_max_and_owner_refreshes_text(conn):
    item = docker_mcp.map_repo(DOCKER_PAGE1["results"][0])
    assert base.upsert_item(conn, "mcp_servers", item) == "inserted"
    # same canonical row, higher stars, richer description
    bump = dict(item, stars=item["stars"] + 10,
                description="longer description", name="renamed")
    assert base.upsert_item(conn, "mcp_servers", bump) == "updated"
    row = conn.execute("SELECT * FROM mcp_servers").fetchone()
    assert row["stars"] == item["stars"] + 10  # MAX wins
    # same source that created the row is authoritative for its own text
    assert row["name"] == "renamed"
    assert row["description"] == "longer description"
    # lower stars never downgrade
    drop = dict(bump, stars=0)
    assert base.upsert_item(conn, "mcp_servers", drop) == "skipped"
    assert conn.execute("SELECT stars FROM mcp_servers").fetchone()[0] == item["stars"] + 10


# --- scraper mapping + pagination --------------------------------------------


def test_mcp_registry_scrape_maps_and_paginates():
    fetch = _fake_fetch({
        f"{mcp_registry.BASE}?version=latest&limit=100": REGISTRY_PAGE1,
        f"{mcp_registry.BASE}?version=latest&limit=100&cursor=cursor-2": REGISTRY_PAGE2,
    })
    items = list(mcp_registry.scrape(fetch=fetch))
    assert len(items) == 3
    first = items[0]
    assert first["name"] == "Tandem Docs MCP"
    assert first["slug"] == "ac-tandem-docs-mcp"
    assert first["github_url"] == "https://github.com/frumu-ai/tandem"
    assert first["url"] == "https://tandem.ac/docs-mcp"  # websiteUrl wins
    assert first["author"] == "ac.tandem"
    assert first["source"] == "mcp-registry"
    # no repository/website -> remote URL used
    assert items[1]["url"] == "https://api.inference.sh/mcp"
    assert items[1]["github_url"] is None


def test_mcp_registry_limit_stops_early():
    fetch = _fake_fetch({
        f"{mcp_registry.BASE}?version=latest&limit=100": REGISTRY_PAGE1,
    })
    items = list(mcp_registry.scrape(limit=1, fetch=fetch))
    assert len(items) == 1  # never touches page 2


def test_docker_mcp_scrape_maps_and_skips_private():
    fetch = _fake_fetch({
        docker_mcp.BASE: DOCKER_PAGE1,
        DOCKER_PAGE1["next"]: DOCKER_PAGE2,
    })
    items = list(docker_mcp.scrape(fetch=fetch))
    assert [i["slug"] for i in items] == ["docker-mcp-fetch", "docker-mcp-git"]
    fetch_item = items[0]
    assert fetch_item["name"] == "mcp/fetch"
    assert fetch_item["url"] == "https://hub.docker.com/r/mcp/fetch"
    assert fetch_item["stars"] == 1732702 // 1000  # documented pulls proxy
    assert fetch_item["source"] == "docker-mcp"


def test_cline_mcp_scrape_maps():
    items = list(cline_mcp.scrape(fetch=_fake_fetch({cline_mcp.URL: CLINE_PAGE})))
    assert len(items) == 1  # entry without githubUrl dropped
    item = items[0]
    assert item["slug"] == "postmanlabs-postman-mcp-server"
    assert item["github_url"] == "https://github.com/postmanlabs/postman-mcp-server"
    assert item["icon_url"] == "https://postman.com/logo.png"
    assert item["author"] == "postmanlabs"
    assert item["source"] == "cline"
    assert "readmeContent" not in item


def test_apis_guru_scrape_maps_preferred_version():
    items = list(apis_guru.scrape(fetch=_fake_fetch({apis_guru.URL: APIS_GURU_PAGE})))
    assert len(items) == 2
    first = items[0]
    assert first["name"] == "1Forge Finance APIs"
    assert first["url"].endswith("swagger.json")  # v2 fallback
    assert first["category"] == "financial"  # x-apisguru-categories[0]
    assert first["type"] == "openapi"
    assert first["source"] == "apis-guru"
    # no categories -> categorize() fallback
    assert items[1]["category"] == "finance"
    assert items[1]["url"].endswith("openapi.json")


# --- end-to-end idempotency per source ----------------------------------------


@pytest.mark.parametrize("module,url_key,pages,table", [
    (mcp_registry, f"{mcp_registry.BASE}?version=latest&limit=100",
     {f"{mcp_registry.BASE}?version=latest&limit=100": REGISTRY_PAGE1,
      f"{mcp_registry.BASE}?version=latest&limit=100&cursor=cursor-2": REGISTRY_PAGE2},
     "mcp_servers"),
    (docker_mcp, docker_mcp.BASE,
     {docker_mcp.BASE: DOCKER_PAGE1, DOCKER_PAGE1["next"]: DOCKER_PAGE2},
     "mcp_servers"),
    (cline_mcp, cline_mcp.URL, {cline_mcp.URL: CLINE_PAGE}, "mcp_servers"),
    (apis_guru, apis_guru.URL, {apis_guru.URL: APIS_GURU_PAGE}, "tools"),
])
def test_full_run_is_idempotent(conn, module, url_key, pages, table):
    del url_key
    fetch = _fake_fetch(pages)
    first = base.ingest_items(conn, table, module.scrape(fetch=fetch), module.SOURCE_LABEL)
    total = first["fetched"]
    assert first["inserted"] == total and first["errors"] == 0
    second = base.ingest_items(conn, table, module.scrape(fetch=fetch), module.SOURCE_LABEL)
    assert second["inserted"] == 0
    assert second["updated"] + second["skipped"] == total
    assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == total
    for row in conn.execute(f"SELECT * FROM {table}").fetchall():
        assert row["source"] == module.SOURCE_LABEL
        assert json.loads(row["sources"]) == [module.SOURCE_LABEL]
        assert row["canonical_key"]
        assert row["ingested_at"]


# --- F1-part-B fixtures (shapes verified live 2026-08-01) ---------------------

A2A_REGISTRY_PAGE1 = {
    "agents": [
        {"protocolVersion": "0.3.0", "name": "Name Whisper",
         "description": "ENS intelligence for AI agents: name search.",
         "author": "NameWhisper",
         "wellKnownURI": "https://namewhisper.ai/.well-known/agent-card.json",
         "url": "https://namewhisper.ai/a2a",
         "version": "1.0.0",
         "provider": {"organization": "NameWhisper",
                      "url": "https://namewhisper.ai/"},
         "iconUrl": None,
         "capabilities": {"streaming": False},
         "skills": [{"id": "search_ens_names", "name": "Search Ens Names"}]},
        {"protocolVersion": "0.3.0", "name": "Cardless",
         "description": "no url at all -> skipped",
         "skills": []},
    ],
    "total": 3, "limit": 100, "offset": 0,
}
A2A_REGISTRY_PAGE2 = {
    "agents": [
        {"protocolVersion": "0.3.0", "name": "Solo Agent",
         "description": "Lives on page two.",
         "wellKnownURI": "https://solo.example/.well-known/agent-card.json",
         "url": "",
         "skills": []},
    ],
    "total": 3, "limit": 100, "offset": 2,
}

A2ALIST_PAGE = {
    "agents": [
        {"id": 154, "name": "Run402", "slug": "run402",
         "description": "AI-native infrastructure platform.",
         "category": "infrastructure", "url": "https://run402.com",
         "agent_card_url": None, "skills": ["Postgres", "MCP"],
         "auth_type": "none", "provider": "Kychee, Inc.",
         "verified": True},
        {"id": 155, "name": "Carded", "slug": "carded",
         "description": "Has an explicit agent card URL.",
         "category": "", "url": "https://carded.example",
         "agent_card_url": "https://carded.example/.well-known/agent.json",
         "skills": [], "verified": False},
    ],
    "total": 2, "page": 1, "per_page": 200,
}

GIT_TREE = {
    "truncated": False,
    "tree": [
        {"path": "skills/brainstorming/SKILL.md", "type": "blob"},
        {"path": "skills/nested/brainstorming/SKILL.md", "type": "blob"},
        {"path": "README.md", "type": "blob"},
        {"path": "skills", "type": "tree"},
    ],
}
SKILL_MD_BRAINSTORMING = """---
name: brainstorming
description: "You MUST use this before any creative work - explores intent."
tags: [design, planning]
---

# Brainstorming

Body text.
"""
SKILL_MD_NO_FM = """# No frontmatter here

Just markdown.
"""

# --- agents_a2a ------------------------------------------------------------


def test_agents_a2a_registry_maps_and_paginates():
    fetch = _fake_fetch({
        f"{agents_a2a.REGISTRY_BASE}?limit=100&offset=0": A2A_REGISTRY_PAGE1,
        f"{agents_a2a.REGISTRY_BASE}?limit=100&offset=2": A2A_REGISTRY_PAGE2,
    })
    items = list(agents_a2a.scrape_registry(fetch=fetch))
    assert len(items) == 2  # card without any URL dropped
    first = items[0]
    assert first["name"] == "Name Whisper"
    assert first["slug"] == "name-whisper"
    assert first["url"] == "https://namewhisper.ai/a2a"
    assert first["protocol"] == "a2a"
    assert first["provider_name"] == "NameWhisper"
    assert first["provider_url"] == "https://namewhisper.ai/"
    assert first["skills_count"] == 1
    assert json.loads(first["agent_card"])["protocolVersion"] == "0.3.0"
    assert first["source"] == "a2a-registry"
    # empty `url` falls back to wellKnownURI
    assert items[1]["url"] == "https://solo.example/.well-known/agent-card.json"


def test_agents_a2a_a2alist_maps_card_url_fallback():
    items = list(agents_a2a.scrape_a2alist(
        fetch=_fake_fetch({
            f"{agents_a2a.A2ALIST_BASE}?per_page=200&page=1": A2ALIST_PAGE})))
    assert len(items) == 2
    first = items[0]
    assert first["slug"] == "run402"
    assert first["url"] == "https://run402.com"  # agent_card_url null -> url
    assert first["category"] == "infrastructure"
    assert first["is_verified"] == 1
    assert first["source"] == "a2alist"
    # explicit agent_card_url wins; empty category -> categorize()
    assert items[1]["url"] == "https://carded.example/.well-known/agent.json"
    assert items[1]["category"] == "general"


def test_agents_a2a_idempotent(conn):
    fetch = _fake_fetch({
        f"{agents_a2a.REGISTRY_BASE}?limit=100&offset=0": A2A_REGISTRY_PAGE1,
        f"{agents_a2a.REGISTRY_BASE}?limit=100&offset=2": A2A_REGISTRY_PAGE2,
    })
    first = base.ingest_items(conn, "agents",
                              agents_a2a.scrape_registry(fetch=fetch),
                              agents_a2a.REGISTRY_LABEL)
    assert first["inserted"] == 2 and first["errors"] == 0
    second = base.ingest_items(conn, "agents",
                               agents_a2a.scrape_registry(fetch=fetch),
                               agents_a2a.REGISTRY_LABEL)
    assert second["inserted"] == 0
    assert conn.execute("SELECT COUNT(*) FROM agents").fetchone()[0] == 2
    row = conn.execute("SELECT * FROM agents WHERE slug='name-whisper'").fetchone()
    assert row["canonical_key"] == "namewhisper.ai/a2a"
    assert json.loads(row["sources"]) == ["a2a-registry"]


# --- git_skills ---------------------------------------------------------------


def test_git_skills_frontmatter_parse():
    fm = git_skills.parse_frontmatter(SKILL_MD_BRAINSTORMING)
    assert fm["name"] == "brainstorming"
    assert fm["description"].startswith("You MUST use this")
    assert fm["tags"] == ["design", "planning"]
    assert git_skills.parse_frontmatter(SKILL_MD_NO_FM) == {}
    assert git_skills.parse_frontmatter("") == {}


def test_git_skills_scrape_maps_and_dedupes_slugs():
    raws = {
        "https://raw.githubusercontent.com/obra/superpowers/HEAD/skills/brainstorming/SKILL.md":
            SKILL_MD_BRAINSTORMING,
        "https://raw.githubusercontent.com/obra/superpowers/HEAD/skills/nested/brainstorming/SKILL.md":
            SKILL_MD_NO_FM,
    }

    def fetch_raw(url, **_kw):
        return raws[url]

    items = list(git_skills.scrape_repo(
        "obra/superpowers", "obra-superpowers",
        fetch=_fake_fetch({
            "https://api.github.com/repos/obra/superpowers/git/trees/HEAD?recursive=1":
                GIT_TREE}),
        fetch_raw=fetch_raw, sleep=lambda _s: None))
    assert len(items) == 2
    first = items[0]
    assert first["slug"] == "obra-superpowers-brainstorming"
    assert first["name"] == "brainstorming"
    assert first["description"].startswith("You MUST use this")
    assert first["tags"] == "design,planning"
    assert first["url"] == ("https://github.com/obra/superpowers/blob/HEAD/"
                            "skills/brainstorming/SKILL.md")
    assert first["source"] == "obra-superpowers"
    # same dirname in a nested path -> deterministic -2 suffix
    assert items[1]["slug"] == "obra-superpowers-brainstorming-2"
    assert items[1]["name"] == "brainstorming"  # dirname fallback, no FM


def test_git_skills_tree_403_skips_repo(capsys):
    def fetch(url, **_kw):
        raise RuntimeError("fetch_json failed after 3 attempts: 403 Forbidden")

    items = list(git_skills.scrape_repo("x/y", "x-label", fetch=fetch))
    assert items == []
    assert "403" in capsys.readouterr().err


def test_git_skills_limit_per_repo():
    raws = {
        "https://raw.githubusercontent.com/obra/superpowers/HEAD/skills/brainstorming/SKILL.md":
            SKILL_MD_BRAINSTORMING,
    }
    items = list(git_skills.scrape_repo(
        "obra/superpowers", "obra-superpowers", limit=1,
        fetch=_fake_fetch({
            "https://api.github.com/repos/obra/superpowers/git/trees/HEAD?recursive=1":
                GIT_TREE}),
        fetch_raw=lambda url, **kw: raws[url], sleep=lambda _s: None))
    assert len(items) == 1  # second SKILL.md never fetched


def test_git_skills_idempotent(conn):
    raws = {
        "https://raw.githubusercontent.com/obra/superpowers/HEAD/skills/brainstorming/SKILL.md":
            SKILL_MD_BRAINSTORMING,
        "https://raw.githubusercontent.com/obra/superpowers/HEAD/skills/nested/brainstorming/SKILL.md":
            SKILL_MD_NO_FM,
    }
    kw = dict(
        fetch=_fake_fetch({
            "https://api.github.com/repos/obra/superpowers/git/trees/HEAD?recursive=1":
                GIT_TREE}),
        fetch_raw=lambda url, **_kw: raws[url], sleep=lambda _s: None)
    first = base.ingest_items(
        conn, "skills",
        git_skills.scrape_repo("obra/superpowers", "obra-superpowers", **kw),
        "obra-superpowers")
    assert first["inserted"] == 2 and first["errors"] == 0
    second = base.ingest_items(
        conn, "skills",
        git_skills.scrape_repo("obra/superpowers", "obra-superpowers", **kw),
        "obra-superpowers")
    assert second["inserted"] == 0
    rows = conn.execute("SELECT * FROM skills").fetchall()
    assert len(rows) == 2
    assert rows[0]["canonical_key"] == ("obra/superpowers/blob/head/"
                                        "skills/brainstorming/skill.md")
    # ^ blob URLs go through the SAME documented canonicalization as every
    # other source (dedupe.canonical_key: lowercase + collapse the
    # "github.com/" prefix), pinned by test_canonical_key in
    # test_ingest_dedupe.py — the wip commit's expectation of a
    # case-preserving, host-keeping key contradicted those rules.



