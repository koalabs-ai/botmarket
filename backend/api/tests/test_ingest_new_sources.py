"""Scrapers added 2026-09-18: docker_registry, hf_spaces, x402_bazaar."""
import sqlite3

from api.scripts.ingest import base, docker_registry, hf_spaces, x402_bazaar


# ---------- docker_registry ----------

YAML_OK = """
name: github-official
image: ghcr.io/github/github-mcp-server
meta: {category: devops, tags: [github, devops]}
about: {title: GitHub Official, description: Official GitHub MCP Server}
source: {project: https://github.com/github/github-mcp-server}
"""


def test_docker_registry_maps_yaml_and_skips_broken():
    tree = {"tree": [
        {"path": "servers/github-official/server.yaml"},
        {"path": "servers/broken/server.yaml"},
        {"path": "servers/github-official/readme.md"},
    ]}
    raws = {
        docker_registry.RAW_BASE + "servers/github-official/server.yaml": YAML_OK,
        docker_registry.RAW_BASE + "servers/broken/server.yaml": "name: [unclosed",
    }
    items = list(docker_registry.scrape(fetch=lambda u: tree, fetch_raw=raws.__getitem__))
    assert len(items) == 1
    it = items[0]
    assert it["slug"] == "docker-mcp-github-official"
    assert it["github_url"] == "https://github.com/github/github-mcp-server"
    assert it["category"] == "devops"
    assert it["install_command"] == "docker mcp server enable github-official"


# ---------- hf_spaces ----------

def test_hf_spaces_gate_on_likes():
    spaces = [
        {"id": "a/tool", "likes": 40, "subdomain": "a-tool",
         "cardData": {"title": "Tool", "short_description": "Does X"}},
        {"id": "b/demo", "likes": 1},
    ]
    items = list(hf_spaces.scrape(fetch=lambda u: spaces))
    assert len(items) == 1
    assert items[0]["url"] == "https://huggingface.co/spaces/a/tool"
    assert items[0]["install_command"] == "https://a-tool.hf.space/gradio_api/mcp/sse"


# ---------- x402_bazaar ----------

def _res(url, calls=10, amount="3000"):
    return {
        "resource": url, "description": "ERC20 balance",
        "accepts": [
            {"scheme": "batch-settlement", "amount": amount, "network": "eip155:8453",
             "payTo": "0xB", "extra": {"name": "USD Coin"}},
            {"scheme": "exact", "amount": amount, "network": "eip155:8453",
             "payTo": "0xA", "extra": {"name": "USD Coin"}},
        ],
        "quality": {"l30DaysTotalCalls": calls},
    }


def test_x402_bazaar_maps_price_and_filters():
    page = {"items": [
        _res("https://api.onesource.io/api/chain/erc20-balance"),
        _res("https://idle.example/x", calls=0),
        _res("javascript:alert(1)"),
    ], "pagination": {"total": 3}}
    items = list(x402_bazaar.scrape(fetch=lambda u: page))
    assert len(items) == 1
    it = items[0]
    assert it["price"] == "0.003" and it["currency"] == "USDC"
    assert it["wallet"] == "0xA"  # exact wins the tie
    assert it["provider"] == "api.onesource.io"
    assert it["calls_30d"] == 10


def test_x402_upsert_after_ensure_columns():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE x402_services (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,"
        " slug TEXT UNIQUE NOT NULL, description TEXT, url TEXT, category TEXT, wallet TEXT,"
        " network TEXT, price TEXT, currency TEXT, icon_url TEXT, provider TEXT,"
        " status TEXT, created_at TEXT, protocol TEXT)"
    )
    base.ensure_columns(conn, "x402_services", base.X402_EXTRA_COLUMNS)
    base.ensure_columns(conn, "x402_services", base.X402_EXTRA_COLUMNS)  # idempotent
    item = x402_bazaar.map_resource(_res("https://api.onesource.io/a"))
    assert base.upsert_item(conn, "x402_services", dict(item)) == "inserted"
    assert base.upsert_item(conn, "x402_services", dict(item)) == "skipped"


# ---------- base URL guard ----------

def test_upsert_drops_non_http_urls():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, slug TEXT UNIQUE,"
                 " url TEXT, github_url TEXT, source TEXT)")
    base.upsert_item(conn, "t", {"name": "x", "slug": "x", "source": "s",
                                 "url": "javascript:alert(1)",
                                 "github_url": "https://github.com/a/b"})
    row = conn.execute("SELECT url, github_url FROM t").fetchone()
    assert row["url"] is None and row["github_url"] == "https://github.com/a/b"
