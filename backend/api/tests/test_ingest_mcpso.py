"""Tests for api.scripts.ingest.mcpso — mcp.so scraper.

Fixtures are hand-written mirrors of the shapes verified live 2026-08-01:
the site is a TanStack Start app whose /servers pages embed a dehydrated
JS payload (``servers:$R[n]=[...]``, ``void 0`` / ``!0`` literals, escaped
strings) — NOT the Next.js ``_next/data/<buildId>/`` JSON the original
briefing assumed. Network is never touched: ``scrape(..., fetch=fake,
fetch_html_fn=fake)`` injects the fixtures.

Covers the three strategies plus the mandated graceful degradation: build
id rotated / unrecognized format -> zero items, warning on stderr, no
exception (the CLI summary line stays exit-0).
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from api.scripts.ingest import base, mcpso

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
"""

# --- Fixtures mirroring real shapes (verified live 2026-08-01) --------------

# Current reality: TanStack Start SPA, no __NEXT_DATA__ / buildId anywhere.
HOME_TSR = (
    '<!DOCTYPE html><html lang="en"><head>'
    '<link rel="stylesheet" href="/assets/index-DAHLDnko.css"/></head>'
    '<body><script async="" src="/assets/index-CnITAL7w.js"></script></body></html>'
)

# Legacy shape from the briefing era (kept for the _next/data path test).
HOME_NEXT = (
    '<!DOCTYPE html><html><body>'
    '<script id="__NEXT_DATA__" type="application/json">'
    '{"props":{},"buildId":"kX9abc123build","page":"/"}</script>'
    '</body></html>'
)

# Dehydrated /servers payload, abridged. Mirrors live quirks: $R refs,
# void 0 optionals, !0/!1 booleans, escaped newlines/quotes in strings,
# and both plain-uuid and srv_-prefixed ids.
TSR_PAGE1 = (
    '<html><body><script>$_TSR.c('
    '$R[14]={i:"\x00servers\x00\x00servers\x00{}",u:1785611126620,s:"success",'
    'l:$R[15]={servers:$R[16]=['
    '$R[17]={id:"d51a995b-5d05-4910-82ca-088f0c7e8b7a",slug:"medplum",'
    'name:"Medplum",tagline:"Medplum is a healthcare platform that helps '
    'you develop compliant applications.",'
    'iconUrl:"https://avatars.githubusercontent.com/u/75462971?v=4",'
    'authorName:"medplum",rating:void 0,installCount:void 0,stars:2545,'
    'verified:!0,featured:!0,categoryName:void 0,status:"published",'
    'isRemote:!1,createdAt:void 0},'
    '$R[18]={id:"srv_a01b4597-9368-414e-94a2-2b4b4448e7ac",'
    'slug:"gpt-researcher",name:"GPT Researcher",'
    'tagline:"An autonomous agent.\\nIt says \\"hi\\" to your LLM.",'
    'iconUrl:void 0,authorName:"assafelovic",stars:28130,verified:!1,'
    'featured:!1,categoryName:"AI & Agents",categorySlug:"ai-agents",'
    'status:"published",isRemote:!1},'
    '$R[19]={id:"ebf52616-7b3a-422d-8ad0-bc29bdc90ebe",slug:"noname",'
    'name:void 0,tagline:void 0,authorName:void 0,stars:void 0,'
    'verified:!1,featured:!1,status:"published"}'
    ']},ssr:!0})($R["tsr"]);</script></body></html>'
)

TSR_PAGE2 = (
    '<html><body><script>$_TSR.c('
    '$R[14]={i:"\x00servers\x00\x00servers\x00{\\"page\\":2}",u:1,s:"success",'
    'l:$R[15]={servers:$R[16]=['
    '$R[17]={id:"f47ac10b-58cc-4372-a567-0e02b2c3d479",slug:"serena",'
    'name:"Serena",tagline:"A powerful MCP toolkit for coding agents.",'
    'authorName:"oraios",stars:26170,verified:!1,featured:!1,'
    'status:"published",isRemote:!1}'
    ']},ssr:!0})($R["tsr"]);</script></body></html>'
)

# Last page: no servers array at all -> pagination stops.
TSR_PAGE_EMPTY = '<html><body><script>$_TSR.c($R[1]={ssr:!0})</script></body></html>'

# Format rotated: neither TSR payload nor buildId.
UNKNOWN_PAGE = '<html><body><main>Coming soon</main></body></html>'

SITEMAP_INDEX = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    '<sitemap><loc>https://mcp.so/sitemap.xml?section=static</loc></sitemap>'
    '<sitemap><loc>https://mcp.so/sitemap.xml?section=servers&amp;page=1</loc></sitemap>'
    '<sitemap><loc>https://mcp.so/sitemap.xml?section=servers&amp;page=2</loc></sitemap>'
    '</sitemapindex>'
)
SITEMAP_SERVERS_P1 = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    '<url><loc>https://mcp.so/servers/firecrawl</loc>'
    '<lastmod>2026-07-09T05:40:48.692Z</lastmod></url>'
    '<url><loc>https://mcp.so/servers/playwright-microsoft</loc></url>'
    '</urlset>'
)
SITEMAP_SERVERS_P2 = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    '<url><loc>https://mcp.so/servers/serena</loc></url>'
    '</urlset>'
)

NEXT_JSON_P1 = {
    "pageProps": {
        "servers": [
            {"slug": "firecrawl", "name": "Firecrawl",
             "tagline": "The API to search, scrape, and interact with the web.",
             "author": "mendableai", "stars": 147952},
        ],
    },
}
NEXT_JSON_EMPTY = {"pageProps": {"servers": []}}


@pytest.fixture()
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(_SCHEMA)
    yield db
    db.close()


def _fake_html(pages: dict[str, str]):
    def fetch_html(url: str, **_kw):
        assert url in pages, f"unexpected fetch_html: {url}"
        return pages[url]
    return fetch_html


def _fake_json(pages: dict[str, object]):
    def fetch(url: str, **_kw):
        assert url in pages, f"unexpected fetch: {url}"
        return pages[url]
    return fetch


# --- helpers -----------------------------------------------------------------


def test_js_unescape_sequences():
    assert mcpso.js_unescape("line1\\nline2") == "line1\nline2"
    assert mcpso.js_unescape('he says \\"hi\\"') == 'he says "hi"'
    assert mcpso.js_unescape("a\\x3Cb\\x3E") == "a<b>"
    assert mcpso.js_unescape("caf\\u00e9") == "café"
    assert mcpso.js_unescape("plain") == "plain"


def test_detect_format():
    assert mcpso.detect_format(TSR_PAGE1) == "tsr"
    assert mcpso.detect_format(TSR_PAGE_EMPTY) is None
    assert mcpso.detect_format(UNKNOWN_PAGE) is None
    assert mcpso.extract_build_id(HOME_TSR) is None
    assert mcpso.extract_build_id(HOME_NEXT) == "kX9abc123build"


def test_parse_tsr_servers_maps_fields():
    servers = mcpso.parse_tsr_servers(TSR_PAGE1)
    # entry with name:void 0 is dropped by the parser's slug/name check
    assert [s["slug"] for s in servers] == ["medplum", "gpt-researcher"]
    first = servers[0]
    assert first["name"] == "Medplum"
    assert first["author"] == "medplum"
    assert first["stars"] == 2545
    assert first["tagline"].startswith("Medplum is a healthcare platform")
    second = servers[1]  # srv_-prefixed id, escaped string payload
    assert second["slug"] == "gpt-researcher"
    assert second["tagline"] == 'An autonomous agent.\nIt says "hi" to your LLM.'


def test_map_server_prefixes_slug_and_categorizes():
    item = mcpso.map_server({
        "slug": "firecrawl", "name": "Firecrawl",
        "tagline": "Web scraping and crawling API for LLMs.",
        "author": "mendableai", "stars": 147952,
    })
    assert item["slug"] == "mcpso-firecrawl"
    assert item["url"] == "https://mcp.so/servers/firecrawl"
    assert item["category"] == "web-scraping"
    assert item["author"] == "mendableai"
    # mcp.so's own stars are not trustworthy (verified 2026-10-08: the same
    # figure repeats across unrelated tools, and at least one entry has
    # name/author swapped at the source) — never emitted, so upsert_item
    # never touches `stars` for this source. Popularity comes from GitHub.
    assert "stars" not in item
    assert item["source"] == "mcp.so"
    assert mcpso.map_server({"slug": "", "name": "x"}) is None
    assert mcpso.map_server({"slug": "x", "name": ""}) is None


# --- strategy: tsr (current live path) ----------------------------------------


def test_scrape_tsr_paginates_and_stops_on_empty():
    html = _fake_html({
        mcpso.HOME: HOME_TSR,
        f"{mcpso.LIST_BASE}?page=1": TSR_PAGE1,
        f"{mcpso.LIST_BASE}?page=2": TSR_PAGE2,
        f"{mcpso.LIST_BASE}?page=3": TSR_PAGE_EMPTY,
    })
    items = list(mcpso.scrape(fetch_html_fn=html))
    assert [i["slug"] for i in items] == [
        "mcpso-medplum", "mcpso-gpt-researcher", "mcpso-serena"]
    assert mcpso.LAST_MODE == "tsr"
    item = items[0]
    assert item["name"] == "Medplum"
    assert "stars" not in item
    assert item["author"] == "medplum"
    assert item["source"] == "mcp.so"
    assert item["category"] == "health"


def test_scrape_tsr_reuses_detected_first_page():
    calls = []

    def html(url: str, **_kw):
        calls.append(url)
        pages = {mcpso.HOME: HOME_TSR,
                 f"{mcpso.LIST_BASE}?page=1": TSR_PAGE1,
                 f"{mcpso.LIST_BASE}?page=2": TSR_PAGE_EMPTY}
        return pages[url]

    items = list(mcpso.scrape(fetch_html_fn=html))
    assert len(items) == 2
    # home + page1 (detection) + page2; page1 is NOT fetched twice
    assert calls.count(f"{mcpso.LIST_BASE}?page=1") == 1


def test_scrape_tsr_limit_stops_early():
    html = _fake_html({
        mcpso.HOME: HOME_TSR,
        f"{mcpso.LIST_BASE}?page=1": TSR_PAGE1,
    })
    items = list(mcpso.scrape(limit=1, fetch_html_fn=html))
    assert len(items) == 1  # page 2 never fetched


def test_scrape_tsr_page_cap(monkeypatch):
    def html(url: str, **_kw):
        if url == mcpso.HOME:
            return HOME_TSR
        return TSR_PAGE1  # never-empty listing

    monkeypatch.setattr(mcpso, "DEFAULT_MAX_PAGES", 2)
    items = list(mcpso.scrape(fetch_html_fn=html, max_pages=2))
    # 2 pages x 2 valid entries, same slugs deduped across pages
    assert [i["slug"] for i in items] == ["mcpso-medplum", "mcpso-gpt-researcher"]


# --- strategy: next (legacy _next/data path) -----------------------------------


def test_scrape_next_path_via_build_id():
    html = _fake_html({mcpso.HOME: HOME_NEXT})
    fetch = _fake_json({
        f"https://mcp.so/_next/data/kX9abc123build/servers.json?page=1":
            NEXT_JSON_P1,
        f"https://mcp.so/_next/data/kX9abc123build/servers.json?page=2":
            NEXT_JSON_EMPTY,
    })
    items = list(mcpso.scrape(fetch=fetch, fetch_html_fn=html))
    assert len(items) == 1
    assert items[0]["slug"] == "mcpso-firecrawl"
    assert "stars" not in items[0]
    assert mcpso.LAST_MODE == "next"


def test_scrape_next_broken_falls_back_to_tsr(capsys):
    def fetch(url: str, **_kw):
        raise RuntimeError("fetch_json failed after 3 attempts: 404")

    html = _fake_html({
        mcpso.HOME: HOME_NEXT,
        f"{mcpso.LIST_BASE}?page=1": TSR_PAGE1,
        f"{mcpso.LIST_BASE}?page=2": TSR_PAGE_EMPTY,
    })
    items = list(mcpso.scrape(fetch=fetch, fetch_html_fn=html))
    assert len(items) == 2  # TSR fallback took over
    assert mcpso.LAST_MODE == "tsr"
    assert "_next/data path failed" in capsys.readouterr().err


# --- graceful degradation -------------------------------------------------------


def test_scrape_format_changed_falls_back_to_sitemap(capsys):
    html = _fake_html({
        mcpso.HOME: HOME_TSR,                      # no buildId
        f"{mcpso.LIST_BASE}?page=1": UNKNOWN_PAGE,  # no TSR payload
        mcpso.SITEMAP: SITEMAP_INDEX,
        f"{mcpso.SITEMAP}?section=servers&page=1": SITEMAP_SERVERS_P1,
        f"{mcpso.SITEMAP}?section=servers&page=2": SITEMAP_SERVERS_P2,
    })
    items = list(mcpso.scrape(fetch_html_fn=html))
    assert [i["slug"] for i in items] == [
        "mcpso-firecrawl", "mcpso-playwright-microsoft", "mcpso-serena"]
    assert mcpso.LAST_MODE == "sitemap-stubs"
    assert items[0]["description"] is None  # stub mode: slug-only
    assert "stars" not in items[0]
    assert "not recognized" in capsys.readouterr().err


def test_scrape_build_id_rotated_and_sitemap_dead_is_graceful(capsys):
    """The mandated case: build id rotated / format unexpected, sitemap
    broken too -> zero items, warnings, NO exception (CLI stays exit-0)."""
    def html(url: str, **_kw):
        if url == mcpso.HOME:
            return UNKNOWN_PAGE  # buildId gone
        if url.startswith(mcpso.LIST_BASE):
            return UNKNOWN_PAGE  # TSR payload gone
        raise RuntimeError("fetch failed: 503")  # sitemap down

    items = list(mcpso.scrape(fetch_html_fn=html))
    assert items == []
    assert mcpso.LAST_MODE is None
    err = capsys.readouterr().err
    assert "not recognized" in err
    assert "no items" in err


def test_scrape_sitemap_without_servers_sections_is_graceful(capsys):
    html = _fake_html({
        mcpso.HOME: HOME_TSR,
        f"{mcpso.LIST_BASE}?page=1": UNKNOWN_PAGE,
        mcpso.SITEMAP: ('<?xml version="1.0"?><sitemapindex>'
                        '<sitemap><loc>https://mcp.so/sitemap.xml?section=static'
                        '</loc></sitemap></sitemapindex>'),
    })
    assert list(mcpso.scrape(fetch_html_fn=html)) == []
    assert "no servers sections" in capsys.readouterr().err


# --- end-to-end idempotency ------------------------------------------------------


def test_mcpso_idempotent(conn):
    html = _fake_html({
        mcpso.HOME: HOME_TSR,
        f"{mcpso.LIST_BASE}?page=1": TSR_PAGE1,
        f"{mcpso.LIST_BASE}?page=2": TSR_PAGE2,
        f"{mcpso.LIST_BASE}?page=3": TSR_PAGE_EMPTY,
    })
    kw = {"fetch_html_fn": html}
    first = base.ingest_items(conn, "mcp_servers", mcpso.scrape(**kw),
                              mcpso.SOURCE_LABEL)
    assert first["inserted"] == 3 and first["errors"] == 0
    second = base.ingest_items(conn, "mcp_servers", mcpso.scrape(**kw),
                               mcpso.SOURCE_LABEL)
    assert second["inserted"] == 0
    assert second["updated"] + second["skipped"] == 3
    rows = conn.execute("SELECT * FROM mcp_servers").fetchall()
    assert len(rows) == 3
    for row in rows:
        assert row["source"] == "mcp.so"
        assert json.loads(row["sources"]) == ["mcp.so"]
        # no github_url in the listing payload -> key falls back to page URL
        assert row["canonical_key"].startswith("mcp.so/servers/")
        assert row["ingested_at"]


# --- data-quality regression: mcp.so's own name/stars are unreliable --------
#
# Verified live 2026-10-08 by fetching https://mcp.so/servers?page=4 and
# reading the raw dehydrated payload directly (not the rendered HTML cards):
# the entry at slug "firecrawl-firecrawl" carries name:"Umut Naci" (a fork's
# GitHub owner login) with authorName:"firecrawl" IN THE SOURCE PAYLOAD
# ITSELF — this is mcp.so's own data, not something this scraper's regex
# parsing introduces. Four unrelated tools from the official
# modelcontextprotocol/servers monorepo (Time, Redis, Sequential Thinking,
# AWS KB Retrieval) were separately observed sharing one star count
# (88240) — again the monorepo's own figure, mirrored per sub-tool by
# mcp.so. Both pin why `map_server` never emits `stars` (see its docstring).

FIRECRAWL_SWAPPED_NAME_CHUNK = (
    'servers:$R[60]=['
    '$R[62]={id:"srv_95a901ad-644a-444e-b4e0-8344080f8574",'
    'slug:"firecrawl-firecrawl",name:"Umut Naci",'
    'tagline:"The API to search, scrape, and interact with the web at scale.",'
    'iconUrl:"https://avatars.githubusercontent.com/u/135057108?v=4",'
    'authorName:"firecrawl",rating:void 0,ratingCount:void 0,'
    'installCount:void 0,stars:147952,verified:!1,featured:!1,editorPick:!1,'
    'categoryName:"Browser Automation",categorySlug:"browser-automation",'
    'status:"published",isRemote:!1,createdAt:void 0}'
    ']'
)


def test_mcpso_source_payload_has_swapped_name_not_a_parser_bug():
    """Faithful extraction of bad upstream data is correct behavior: the
    scraper must not guess a "better" name — that would fabricate data BotMarket
    didn't actually get from mcp.so."""
    servers = mcpso.parse_tsr_servers(FIRECRAWL_SWAPPED_NAME_CHUNK)
    assert len(servers) == 1
    entry = servers[0]
    assert entry["slug"] == "firecrawl-firecrawl"
    assert entry["name"] == "Umut Naci"  # verbatim from mcp.so, not "Firecrawl"
    assert entry["author"] == "firecrawl"

    item = mcpso.map_server(entry)
    assert item is not None
    assert item["name"] == "Umut Naci"  # preserved as-is, no silent "fix"
    assert "stars" not in item  # garbage 147952 never reaches the catalog


def test_mcpso_shared_monorepo_stars_never_pollute_catalog(conn):
    """Four unrelated sub-tools of one monorepo, same mcp.so stars figure:
    with `stars` no longer emitted, none of it reaches the DB, so a later
    GitHub-sourced update for any one of them is free to set its own
    correct, independent star count."""
    shared_stars_entries = [
        {"slug": "time", "name": "Time", "stars": 88240},
        {"slug": "redis", "name": "Redis", "stars": 88240},
        {"slug": "sequentialthinking", "name": "Sequential Thinking", "stars": 88240},
        {"slug": "aws-kb-retrieval-server", "name": "AWS KB Retrieval", "stars": 88240},
    ]
    for entry in shared_stars_entries:
        item = mcpso.map_server(entry)
        assert item is not None and "stars" not in item
        assert base.upsert_item(conn, "mcp_servers", dict(item)) == "inserted"
    rows = conn.execute("SELECT slug, stars FROM mcp_servers").fetchall()
    assert len(rows) == 4
    # column default (0), never the shared 88240 mcp.so figure
    assert {r["stars"] for r in rows} == {0}
