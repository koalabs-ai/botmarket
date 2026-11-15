"""Tests for the new MCP tools (T4.4): search_skills, search_tools,
get_detail + title/readOnlyHint annotations on every tool in tools/list.
"""

from __future__ import annotations

import json

import pytest


@pytest.fixture()
def mcp(client):
    def call(method, params=None):
        return client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        ).json()["result"]

    return call


@pytest.fixture()
def seeded_slugs(client):
    """Give the seeded skill + tool slugs so get_detail/searches can find them."""
    import sqlite3

    import api.db

    db = sqlite3.connect(api.db.DB_PATH)
    try:
        db.execute("UPDATE skills SET slug='web-scraping' WHERE name='web-scraping'")
        db.execute("UPDATE tools SET slug='echo-tool', status='active' WHERE name='Echo Tool'")
        if db.execute("SELECT COUNT(*) FROM tools").fetchone()[0] == 0:
            db.execute(
                "INSERT INTO tools(name, slug, description, category, status, url)"
                " VALUES (?,?,?,?,?,?)",
                ("Echo Tool", "echo-tool", "Echo utility tool", "utility", "active",
                 "https://echo.example/tool"),
            )
        db.commit()
    finally:
        db.close()


# ---------- tools/list: annotations ----------


def test_tools_list_has_title_and_readonly(mcp):
    tools = mcp("tools/list")["tools"]
    names = {t["name"] for t in tools}
    assert {"search_skills", "search_tools", "get_detail"} <= names
    for t in tools:
        assert isinstance(t.get("title"), str) and t["title"], t["name"]
        assert t.get("annotations", {}).get("readOnlyHint") is True, t["name"]


# ---------- tools/call: search_skills ----------


def test_search_skills_call(mcp, seeded_slugs):
    res = mcp("tools/call", {"name": "search_skills",
                             "arguments": {"query": "scraping"}})
    assert res["isError"] is False
    payload = json.loads(res["content"][0]["text"])
    assert payload["count"] >= 1
    assert payload["skills"][0]["name"] == "web-scraping"


def test_search_skills_query_miss(mcp, seeded_slugs):
    res = mcp("tools/call", {"name": "search_skills",
                             "arguments": {"query": "zzz-nonexistent"}})
    payload = json.loads(res["content"][0]["text"])
    assert payload["count"] == 0 and payload["skills"] == []


def test_search_skills_sin_query_devuelve_el_catalogo(mcp, seeded_slugs):
    """Sin `query` no hay filtro: la skill sembrada sale.

    El camino «sin WHERE» de `_impl_search_skills` es distinto del camino
    con query (WHERE name/description/tags LIKE). Antes no lo cubría
    ningún test y un typo en el ensamblado del SQL lo rompía en silencio.
    """
    res = mcp("tools/call", {"name": "search_skills", "arguments": {}})
    payload = json.loads(res["content"][0]["text"])
    assert payload["count"] >= 1
    assert any(s["slug"] == "web-scraping" for s in payload["skills"])


def test_search_skills_limita_a_100(mcp, seeded_slugs):
    """`limit` se acota a 100 aunque el cliente pida más.

    `_impl_search_skills` hace `min(int(args.get("limit", 20) or 20), 100)`:
    el tope evita que un cliente se pida el catálogo entero. El test fija
    el tope con muchas filas para que no dependa del seed.
    """
    import sqlite3

    import api.db

    db = sqlite3.connect(api.db.DB_PATH)
    try:
        db.executemany(
            "INSERT INTO skills(agent_id, name, description, tags, slug, url, "
            "source, stars) VALUES (?,?,?,?,?,?,?,?)",
            [
                (1, f"bulk-skill-{i}", "bulk", "t", f"bulk-{i}",
                 "https://example/s", "git", i)
                for i in range(150)
            ],
        )
        db.commit()
    finally:
        db.close()

    res = mcp("tools/call", {"name": "search_skills",
                             "arguments": {"limit": 999}})
    payload = json.loads(res["content"][0]["text"])
    assert payload["count"] == 100, payload["count"]
    assert len(payload["skills"]) == 100


# ---------- tools/call: search_tools ----------


def test_search_tools_call(mcp, seeded_slugs):
    res = mcp("tools/call", {"name": "search_tools",
                             "arguments": {"query": "echo"}})
    payload = json.loads(res["content"][0]["text"])
    assert payload["count"] >= 1
    assert any(t["slug"] == "echo-tool" for t in payload["tools"])


def test_search_tools_category_filter(mcp, seeded_slugs):
    res = mcp("tools/call", {"name": "search_tools",
                             "arguments": {"category": "utility"}})
    payload = json.loads(res["content"][0]["text"])
    assert all(t["category"] == "utility" for t in payload["tools"])


# ---------- tools/call: get_detail ----------


def test_get_detail_mcp(mcp, seeded_slugs):
    res = mcp("tools/call", {"name": "get_detail",
                             "arguments": {"slug": "postgres-mcp"}})
    payload = json.loads(res["content"][0]["text"])
    assert payload["entity"] == "mcp"
    assert payload["slug"] == "postgres-mcp"
    assert payload["stars"] == 100


def test_get_detail_agent(mcp, seeded_slugs):
    res = mcp("tools/call", {"name": "get_detail",
                             "arguments": {"slug": "alpha-agent"}})
    payload = json.loads(res["content"][0]["text"])
    assert payload["entity"] == "agent"
    assert payload["is_verified"] == 1


def test_get_detail_tool_and_skill(mcp, seeded_slugs):
    for slug, kind in [("echo-tool", "tool"), ("web-scraping", "skill")]:
        res = mcp("tools/call", {"name": "get_detail", "arguments": {"slug": slug}})
        payload = json.loads(res["content"][0]["text"])
        assert payload["entity"] == kind, slug


def test_get_detail_not_found(mcp, seeded_slugs):
    res = mcp("tools/call", {"name": "get_detail",
                             "arguments": {"slug": "nope-nope"}})
    payload = json.loads(res["content"][0]["text"])
    assert payload["entity"] is None
    assert "not found" in payload["error"]


def test_get_detail_requires_slug(client):
    r = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
              "params": {"name": "get_detail", "arguments": {}}},
    ).json()
    assert "error" in r
    assert r["error"]["code"] == -32603


def test_una_tool_inexistente_devuelve_error_jsonrpc(client):
    """`tools/call` con un nombre que no existe → -32601 (no un 500).

    El dispatcher resuelve el nombre contra TOOL_IMPLS antes de ejecutar
    nada; sin este test, una tool renombrada devolvía un error genérico y
    el cliente no distinguía «tool desconocida» de «tool rota».
    """
    r = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
              "params": {"name": "no_existe_esta_tool", "arguments": {}}},
    ).json()
    assert "error" in r
    assert r["error"]["code"] == -32601
    assert "no_existe_esta_tool" in r["error"]["message"]
