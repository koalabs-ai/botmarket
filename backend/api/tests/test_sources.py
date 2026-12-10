"""Visible attribution: every record credits the catalogs it came from."""
import pathlib
import re

from api.sources import REMOVED_SOURCES, SOURCES, attribution

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
WEEKLY_SCRIPT = REPO_ROOT / "backend" / "scripts" / "run-ingest-weekly.sh"

# scraper module name (as invoked in run-ingest-weekly.sh's $SOURCES list) ->
# the source label(s) it writes. Modules that emit several labels (git_skills,
# agents_a2a) list every label they can produce.
_MODULE_LABELS: dict[str, list[str]] = {
    "mcp_registry": ["mcp-registry"],
    "docker_registry": ["docker-mcp-registry"],
    "docker_mcp": ["docker-mcp"],
    "hf_spaces": ["huggingface"],
    "x402_bazaar": ["x402-bazaar"],
    "cline_mcp": ["cline"],
    "apis_guru": ["apis-guru"],
    "agents_a2a": ["a2a-registry", "a2alist"],
    "git_skills": ["davila7-templates", "wshobson-agents", "anthropics-skills", "obra-superpowers"],
    "mcpso": ["mcp.so"],
    "awesome_ai_agents": ["awesome-ai-agents"],
    "github_repos": ["github"],
    "npm_mcp": ["npm"],
}


def test_weekly_sources_are_all_open():
    """run-ingest-weekly.sh may only run scrapers whose source is open=True.

    Catches a closed source sneaking back into the weekly SOURCES= list —
    e.g. re-adding glama/skillsmp/aiagentsdirectory/apify/smithery.
    """
    text = WEEKLY_SCRIPT.read_text()
    m = re.search(r'^SOURCES="([^"]*)"', text, re.MULTILINE)
    assert m, "run-ingest-weekly.sh must declare SOURCES=\"...\""
    modules = m.group(1).split()
    assert modules, "weekly SOURCES list is empty"
    removed_labels = {r["label"] for r in REMOVED_SOURCES}
    for mod in modules:
        assert mod in _MODULE_LABELS, (
            f"unknown scraper module '{mod}' in run-ingest-weekly.sh — "
            "add it to _MODULE_LABELS in this test"
        )
        for label in _MODULE_LABELS[mod]:
            assert label not in removed_labels, f"{mod} writes removed source {label}"
            assert SOURCES.get(label, {}).get("open") is True, (
                f"module={mod} label={label} is not open=True in SOURCES "
                "but is listed in run-ingest-weekly.sh"
            )


def test_removed_sources_are_closed_not_open():
    for r in REMOVED_SOURCES:
        meta = SOURCES.get(r["label"])
        assert meta is not None, f"removed source {r['label']} missing its SOURCES entry"
        assert meta["open"] is False
        assert r["removed"] and r["reason"]


def test_every_source_listed_first_and_extra_deduped():
    row = {"source": "mcp-registry", "sources": '["mcp-registry", "mcp.so", "cline"]',
           "url": "https://mcp.so/servers/pg", "github_url": "https://github.com/a/pg"}
    got = attribution(row)
    assert [a["label"] for a in got] == ["mcp-registry", "mcp.so", "cline"]
    assert got[0]["name"] == "Official MCP Registry"
    assert got[1]["url"] == "https://mcp.so/servers/pg"  # the record's own page
    assert got[2]["url"] == SOURCES["cline"]["home"]


def test_github_and_npm_record_urls_are_the_live_page():
    row = {"source": "github", "url": "https://github.com/acme/mcp-thing"}
    assert attribution(row)[0]["url"] == "https://github.com/acme/mcp-thing"
    row = {"source": "npm", "url": "https://www.npmjs.com/package/mcp-thing"}
    assert attribution(row)[0]["url"] == "https://www.npmjs.com/package/mcp-thing"


def test_unknown_label_still_credited_and_no_source_is_botmarket():
    assert attribution({"source": "nuevo-catalogo"})[0]["name"] == "nuevo-catalogo"
    assert attribution({"source": None})[0]["label"] == "botmarket"


def test_api_lists_and_details_carry_attribution(client):
    for path in ("/v1/mcps", "/v1/agents", "/v1/services", "/v1/tools", "/v1/frameworks", "/v1/skills"):
        rows = client.get(path).json()
        assert all(r["attribution"] for r in rows), path
    assert client.get("/v1/mcps").json() and client.get("/v1/agents").json()
    slug = client.get("/v1/mcps").json()[0]["slug"]
    assert client.get(f"/v1/mcp/{slug}").json()["attribution"]
    r = client.get("/v1/rankings").json()
    assert all(x["attribution"] for x in r["top_mcps"])


def test_sources_endpoint_counts(client):
    rows = client.get("/v1/sources").json()
    assert any(r["label"] == "mcp-registry" and r["terms"] for r in rows)
    assert sum(r["records"] for r in rows) > 0


def test_hidden_rows_404_on_detail(client):
    from api.db import get_db
    slug = client.get("/v1/mcps").json()[0]["slug"]
    db = get_db()
    db.execute("UPDATE mcp_servers SET status='hidden' WHERE slug=?", (slug,))
    db.commit()
    db.close()
    assert client.get(f"/v1/mcp/{slug}").status_code == 404


def test_mcp_detail_exposes_owner_docs_and_setup_links(client):
    import sqlite3

    import api.db

    slug = client.get("/v1/mcps").json()[0]["slug"]
    assert client.get(f"/v1/mcp/{slug}").json()["docs_url"] is None
    db = sqlite3.connect(api.db.DB_PATH)
    try:
        db.execute(
            "UPDATE mcp_servers SET docs_url = ?, setup_url = ? WHERE slug = ?",
            ("https://example.com/docs", "https://example.com/docs/mcp", slug),
        )
        db.commit()
    finally:
        db.close()
    got = client.get(f"/v1/mcp/{slug}").json()
    assert got["docs_url"] == "https://example.com/docs"
    assert got["setup_url"] == "https://example.com/docs/mcp"


def test_apewisdom_mcp_source_registered_free_and_open():
    src = SOURCES["apewisdom-mcp"]
    assert src["open"] is True
    assert src["cost"] == "free"
    assert src["home"].startswith("https://apewisdom.io")
    assert src["terms"]
