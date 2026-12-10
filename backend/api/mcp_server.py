"""MCP server transport for BotMarket.

Implements MCP spec 2025-06 minimum: `initialize`, `tools/list`, `tools/call`.
Transport: JSON-RPC 2.0 over HTTP (POST). Connectable from Claude Desktop,
Cursor, Cline, Continue, etc.

Tools exposed:
  - search_mcps(query, category?, limit?)
  - search_agents(query, category?, limit?)
  - search_protocols(kind?, query?)
  - get_x402_services(category?)
  - list_quests(status?)
  - get_stats()
  - search_skills(query, limit?)
  - search_tools(query, category?, limit?)
  - get_detail(slug)
"""

from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from . import catalog
from . import quality
from . import search as catalog_search
from . import skill_install
from .db import get_db
from .sources import with_attribution

router = APIRouter()

PROTOCOL_VERSION = "2025-06-18"
PUBLIC_URL = "https://botmarket.bot"
SERVER_NAME = "botmarket"
SERVER_VERSION = "3.0.0"
SERVER_INSTRUCTIONS = (
    "BotMarket is a directory of what agents can use: MCP servers, agent skills, tools, A2A agents "
    "and protocols. Start with `search`, which looks across all of them. Each MCP result has "
    "`install` (command, ready-to-paste config, values it needs); install.kind `source` means only "
    "a repository exists, so follow its README. Use `get_detail` with a slug for one result. "
    "`stars_scope: repo-shared` means the stars belong to a parent repository, not to this item. "
    "Listings are third-party and unreviewed: tell the user what you intend to install before you do."
)
_HIDDEN_PROP: dict[str, Any] = {
    "type": "boolean", "default": False,
    "description": "Also return duplicates and listings with no link to the project (left out by default).",
}

# Filters shared by the catalog search tools (same meaning as the REST lists, see catalog.py).
_BROWSE_PROPS: dict[str, Any] = {
    "language": {"type": "string", "description": "Programming language, e.g. Python. Known for few rows."},
    "license": {"type": "string", "description": "SPDX licence id, e.g. MIT. Known for few rows."},
    "open": {"type": "boolean", "description": "true = only repos that declare a licence; false = only those that do not."},
    "updated_days": {"type": "integer", "minimum": 1, "description": "Only repos pushed in the last N days."},
}
_OFFSET_PROP: dict[str, Any] = {"type": "integer", "minimum": 0, "default": 0, "description": "Rows to skip."}


def _sort_prop(kind: str, default: str) -> dict[str, Any]:
    return {"type": "string", "enum": list(catalog.SORTS[kind]), "default": default}


def _browse_args(args: dict) -> dict[str, Any]:
    days = args.get("updated_days")
    opened = args.get("open")
    return {
        "language": args.get("language") or None,
        "license": args.get("license") or None,
        "is_open": None if opened is None else opened not in (False, 0, "false", "0"),
        "updated_days": max(int(days), 1) if days else None,
    }


def _offset(args: dict) -> int:
    return max(int(args.get("offset") or 0), 0)


# Tool definitions — minimal JSON Schema 2020-12.
TOOLS: list[dict[str, Any]] = [
    {
        "name": "search",
        "title": "Search everything",
        "annotations": {"readOnlyHint": True},
        "description": (
            "Search BotMarket across MCP servers, agent skills, tools and agents at once, best match "
            "first. Start here when you do not yet know what kind of thing solves the task. MCP "
            "results include how to install them."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What you need, e.g. 'postgres', 'knowledge graph'."},
                "limit": {
                    "type": "integer", "default": 5, "maximum": 25,
                    "description": "Max results per kind (default 5, max 25).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_mcps",
        "title": "Search MCP servers",
        "annotations": {"readOnlyHint": True},
        "description": (
            "Search the BotMarket catalog of MCP servers, best match first. Returns name, description, "
            "category, repository, stars, and `install` (command, config, required values). Use to "
            "find a server for a capability (e.g. 'github', 'postgres', 'browser')."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Free-text query."},
                "category": {"type": "string", "description": "Optional category filter."},
                **_BROWSE_PROPS,
                "include_hidden": _HIDDEN_PROP,
                "sort": _sort_prop("mcps", "stars"),
                "limit": {
                    "type": "integer",
                    "description": "Max results (default 20, max 100).",
                    "default": 20,
                    "maximum": 100,
                },
                "offset": _OFFSET_PROP,
            },
        },
    },
    {
        "name": "search_agents",
        "title": "Search agents",
        "annotations": {"readOnlyHint": True},
        "description": (
            "Search the BotMarket catalog of A2A-compatible AI agents. Each agent "
            "is self-describing via .well-known/agent-card.json."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "category": {"type": "string"},
                "limit": {"type": "integer", "default": 20, "maximum": 100},
            },
        },
    },
    {
        "name": "search_protocols",
        "title": "Search protocols",
        "annotations": {"readOnlyHint": True},
        "description": (
            "List protocols tracked by BotMarket: MCP, A2A, x402, MTP (Machine Tree "
            "Protocol), MRP, L402, AP2, ACP, ANP, AGNTCY, etc. Filter by kind: "
            "payments | agents | context | discovery | identity."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["payments", "agents", "context", "discovery", "identity"],
                },
                "query": {"type": "string"},
            },
        },
    },
    {
        "name": "get_x402_services",
        "title": "Get x402 services",
        "annotations": {"readOnlyHint": True},
        "description": "List services accepting agent-native payments (x402, MTP, MRP, L402).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {"type": "string"},
                "query": {"type": "string", "description": "Free-text query."},
                "limit": {"type": "integer", "default": 50, "maximum": 200},
            },
        },
    },
    {
        "name": "list_quests",
        "title": "List quests",
        "annotations": {"readOnlyHint": True},
        "description": (
            "List BotMarket quests: verifiable tasks that seed the network (replicate a ceiba node, "
            "submit a working MCP). Experimental: no payouts yet."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["active", "paused", "ended"],
                    "default": "active",
                },
            },
        },
    },
    {
        "name": "get_stats",
        "title": "Get stats",
        "annotations": {"readOnlyHint": True},
        "description": "Get global BotMarket stats (counts of agents, MCPs, protocols, etc).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "search_skills",
        "title": "Search skills",
        "description": (
            "Search the BotMarket catalog of agent skills. Returns name, description, "
            "tags, URL, and source. Use to find a skill for a given task "
            "(e.g. 'web-scraping', 'pdf')."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Free-text query."},
                **_BROWSE_PROPS,
                "sort": _sort_prop("skills", "stars"),
                "limit": {
                    "type": "integer",
                    "description": "Max results (default 20, max 100).",
                    "default": 20,
                    "maximum": 100,
                },
                "offset": _OFFSET_PROP,
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "search_tools",
        "title": "Search tools",
        "description": (
            "Search the BotMarket catalog of AI tools. Returns name, description, "
            "category, and URL. Use to discover tools for a capability or category."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Free-text query."},
                "category": {"type": "string", "description": "Optional category filter."},
                "type": {"type": "string", "description": "Optional tool type filter."},
                "sort": _sort_prop("tools", "name"),
                "limit": {
                    "type": "integer",
                    "description": "Max results (default 20, max 100).",
                    "default": 20,
                    "maximum": 100,
                },
                "offset": _OFFSET_PROP,
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "get_detail",
        "title": "Get entity detail",
        "description": (
            "Get full detail of one catalog entity by slug. Searches agents, MCP "
            "servers, tools, skills, and frameworks; returns the first match with "
            "its entity type."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["slug"],
            "properties": {
                "slug": {"type": "string", "description": "Entity slug (unique identifier)."},
            },
        },
        "annotations": {"readOnlyHint": True},
    },
]


# ---- Tool implementations ----

def _row_dict(row) -> dict:
    return {k: row[k] for k in row.keys()}


_MCP_SELECT = (
    "SELECT id, slug, name, description, url, github_url, category, install_command, install_kind, "
    "install_needs, stars, stars_scope, language, license, is_open, pushed_at, source, sources "
    "FROM mcp_servers WHERE id IN "
)
_SKILL_SELECT = (
    "SELECT s.id AS id, s.slug, s.name, s.description, s.tags, s.url, s.source, s.stars, s.stars_scope, "
    "s.language, s.license, s.is_open, s.pushed_at FROM skills s WHERE s.id IN "
)


def _present_mcps(rows) -> list[dict]:
    return [quality.present_mcp(d) for d in with_attribution(rows)]


def _present_skills(rows) -> list[dict]:
    out = []
    for d in with_attribution(rows):
        info = skill_install.classify(d.get("url"), d.get("slug") or "")
        d["install"] = skill_install.install_block(info)
        out.append(d)
    return out


def _impl_search(args: dict) -> dict:
    q = (args.get("query") or args.get("q") or "").strip()
    if not q:
        raise ValueError("query is required")
    limit = max(min(int(args.get("limit", 5) or 5), 25), 1)
    db = get_db()
    try:
        ids, mcp_total = catalog_search.search_ids(
            db, "mcps", q, ["status='active'", "listed=1"], [], limit, 0)
        mcps = _present_mcps(catalog_search.fetch_in_order(db, _MCP_SELECT, ids))
        ids, skill_total = catalog_search.search_ids(db, "skills", q, ["s.listed=1"], [], limit, 0, alias="s")
        skills = _present_skills(catalog_search.fetch_in_order(db, _SKILL_SELECT, ids))
        ids, tool_total = catalog_search.search_ids(db, "tools", q, ["status='active'"], [], limit, 0)
        tools = with_attribution(catalog_search.fetch_in_order(
            db, "SELECT id, slug, name, description, url, category, type, source, sources FROM tools WHERE id IN ", ids))
        ids, agent_total = catalog_search.search_ids(db, "agents", q, ["status='active'"], [], limit, 0)
        agents = with_attribution(catalog_search.fetch_in_order(
            db, "SELECT id, slug, name, description, url, category, protocol, skills_count, health_ok, "
                "is_verified, source, sources FROM agents WHERE id IN ", ids))
        return {
            "mcps": mcps, "skills": skills, "tools": tools, "agents": agents,
            "totals": {"mcps": mcp_total, "skills": skill_total, "tools": tool_total, "agents": agent_total},
        }
    finally:
        db.close()


def _impl_search_mcps(args: dict) -> dict:
    q = args.get("query") or args.get("q") or ""
    limit = min(int(args.get("limit", 20) or 20), 100)
    sort = args.get("sort")
    where, params = ["status='active'"], []
    if not args.get("include_hidden"):
        where.append("listed=1")
    extra_where, extra_params = catalog.mcp_where(
        category=args.get("category"), pricing=args.get("pricing"), tag=args.get("tag"),
        **_browse_args(args),
    )
    where += extra_where
    params += extra_params
    order = catalog.order_by("mcps", sort, "stars")
    db = get_db()
    try:
        if q:
            ids, total = catalog_search.search_ids(
                db, "mcps", q, where, params, limit, _offset(args), order=order if sort else None
            )
        else:
            clause = " AND ".join(where)
            # Aliased "t" to match mcp_where()/order_by(), which qualify the columns
            # mcp_servers_fts also indexes (name/category/tags) for the q-search path.
            total = db.execute("SELECT COUNT(*) FROM mcp_servers t WHERE " + clause, params).fetchone()[0]
            ids = [r[0] for r in db.execute(
                "SELECT t.id FROM mcp_servers t WHERE " + clause + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                [*params, limit, _offset(args)],
            )]
        rows = catalog_search.fetch_in_order(db, _MCP_SELECT, ids)
        return {"mcps": _present_mcps(rows), "count": len(rows), "total": total}
    finally:
        db.close()


def _impl_search_agents(args: dict) -> dict:
    q = args.get("query") or args.get("q") or ""
    category = args.get("category")
    limit = min(int(args.get("limit", 20) or 20), 100)
    where, params = ["status='active'"], []
    if category:
        where.append("t.category = ?")
        params.append(category)
    select = (
        "SELECT id, slug, name, description, url, category, protocol, "
        "skills_count, health_ok, is_verified, source, sources FROM agents WHERE id IN "
    )
    db = get_db()
    try:
        if q:
            ids, _ = catalog_search.search_ids(db, "agents", q, where, params, limit, 0)
        else:
            ids = [r[0] for r in db.execute(
                "SELECT t.id FROM agents t WHERE " + " AND ".join(where) + " ORDER BY t.name LIMIT ?",
                [*params, limit],
            )]
        rows = catalog_search.fetch_in_order(db, select, ids)
        return {"agents": with_attribution(rows), "count": len(rows)}
    finally:
        db.close()


def _impl_search_protocols(args: dict) -> dict:
    kind = args.get("kind")
    q = args.get("query") or args.get("q") or ""
    where, params = [], []
    if kind:
        where.append("kind = ?")
        params.append(kind)
    if q:
        where.append("(name LIKE ? OR summary LIKE ? OR slug LIKE ?)")
        params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
    sql = "SELECT slug, name, kind, sponsor, year, status, url, summary, tags FROM protocols"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY name"
    db = get_db()
    try:
        rows = db.execute(sql, params).fetchall()
        return {"protocols": [_row_dict(r) for r in rows], "count": len(rows)}
    finally:
        db.close()


def _impl_get_x402_services(args: dict) -> dict:
    category = args.get("category")
    query = args.get("query")
    try:
        limit = max(1, min(int(args.get("limit") or 50), 200))
    except (TypeError, ValueError):
        limit = 50
    where, params = ["status='active'"], []
    if category:
        where.append("category = ?")
        params.append(category)
    if query:
        where.append("(name LIKE ? OR description LIKE ?)")
        params.extend([f"%{query}%", f"%{query}%"])
    sql = (
        "SELECT slug, name, description, url, category, network, price, "
        "currency, provider, protocol, source, sources "
        "FROM x402_services WHERE " + " AND ".join(where)
        + " ORDER BY COALESCE(calls_30d, 0) DESC, name LIMIT ?"
    )
    params.append(limit)
    db = get_db()
    try:
        rows = db.execute(sql, params).fetchall()
        return {"services": with_attribution(rows), "count": len(rows)}
    finally:
        db.close()


def _impl_list_quests(args: dict) -> dict:
    status = args.get("status", "active")
    db = get_db()
    try:
        # Check the table exists (created in Phase 5 migration).
        check = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='quests'"
        ).fetchone()
        if not check:
            return {"quests": [], "count": 0, "note": "quests table not yet created"}
        rows = db.execute(
            "SELECT slug, title, description, protocol, reward_amount, reward_currency, "
            "status, verification_mode, pool_total, pool_distributed, created_at, ends_at "
            "FROM quests WHERE status = ? ORDER BY created_at DESC",
            (status,),
        ).fetchall()
        return {"quests": [_row_dict(r) for r in rows], "count": len(rows)}
    finally:
        db.close()


def _impl_get_stats(args: dict) -> dict:
    db = get_db()
    try:
        return {
            "agents": int(
                db.execute("SELECT COUNT(*) FROM agents WHERE status='active'").fetchone()[0]
            ),
            "mcps": int(
                db.execute("SELECT COUNT(*) FROM mcp_servers WHERE status='active'").fetchone()[0]
            ),
            "tools": int(
                db.execute("SELECT COUNT(*) FROM tools WHERE status='active'").fetchone()[0]
            ),
            "frameworks": int(db.execute("SELECT COUNT(*) FROM frameworks").fetchone()[0]),
            "protocols": int(db.execute("SELECT COUNT(*) FROM protocols").fetchone()[0]),
            "skills": int(db.execute("SELECT COUNT(*) FROM skills").fetchone()[0]),
            "x402_services": int(
                db.execute(
                    "SELECT COUNT(*) FROM x402_services WHERE status='active'"
                ).fetchone()[0]
            ),
        }
    finally:
        db.close()


def _impl_search_skills(args: dict) -> dict:
    q = args.get("query") or args.get("q") or ""
    limit = min(int(args.get("limit", 20) or 20), 100)
    sort = args.get("sort")
    where, params = ["1=1"], []
    if not args.get("include_hidden"):
        where.append("s.listed=1")
    catalog.add_filters(where, params, **_browse_args(args), prefix="s.")
    # Skills join agents only for sort="agent"; the alias is what the shared sort table uses.
    source = "skills s LEFT JOIN agents a ON a.id = s.agent_id"
    order = catalog.order_by("skills", sort, "stars")
    db = get_db()
    try:
        if q:
            ids, total = catalog_search.search_ids(
                db, "skills", q, where, params, limit, _offset(args), alias="s", from_sql=source,
                order=order if sort else None,
            )
        else:
            clause = " AND ".join(where)
            total = db.execute(f"SELECT COUNT(*) FROM {source} WHERE " + clause, params).fetchone()[0]
            ids = [r[0] for r in db.execute(
                f"SELECT s.id FROM {source} WHERE " + clause + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                [*params, limit, _offset(args)],
            )]
        rows = catalog_search.fetch_in_order(db, _SKILL_SELECT, ids)
        return {"skills": _present_skills(rows), "count": len(rows), "total": total}
    finally:
        db.close()


def _impl_search_tools(args: dict) -> dict:
    q = args.get("query") or args.get("q") or ""
    category = args.get("category")
    limit = min(int(args.get("limit", 20) or 20), 100)
    sort = args.get("sort")
    where, params = ["status='active'"], []
    if category:
        where.append("category = ?")
        params.append(category)
    if args.get("type"):
        where.append("type = ?")
        params.append(args["type"])
    order = catalog.order_by("tools", sort, "name")
    select = "SELECT id, slug, name, description, url, category, type, source, sources FROM tools WHERE id IN "
    db = get_db()
    try:
        if q:
            ids, _ = catalog_search.search_ids(
                db, "tools", q, where, params, limit, _offset(args), order=order if sort else None
            )
        else:
            ids = [r[0] for r in db.execute(
                "SELECT id FROM tools WHERE " + " AND ".join(where) + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                [*params, limit, _offset(args)],
            )]
        rows = catalog_search.fetch_in_order(db, select, ids)
        return {"tools": with_attribution(rows), "count": len(rows)}
    finally:
        db.close()


def _impl_get_detail(args: dict) -> dict:
    slug = args.get("slug") or ""
    if not slug:
        raise ValueError("slug is required")
    db = get_db()
    try:
        queries = [
            ("mcp", "SELECT slug, name, description, url, github_url, category, install_command, "
             "install_kind, install_needs, stars, stars_scope, hidden_reason, duplicate_of, source, "
             "sources FROM mcp_servers WHERE slug = ?"),
            ("agent", "SELECT slug, name, description, url, category, protocol, "
             "skills_count, health_ok, is_verified, source, sources FROM agents WHERE slug = ?"),
            ("tool", "SELECT slug, name, description, url, category, source, sources "
             "FROM tools WHERE slug = ?"),
            ("skill", "SELECT slug, name, description, tags, url, source, stars, stars_scope "
             "FROM skills WHERE slug = ?"),
            ("framework", "SELECT slug, name, description, language, stars "
             "FROM frameworks WHERE slug = ?"),
        ]
        for kind, sql in queries:
            row = db.execute(sql, (slug,)).fetchone()
            if row:
                if kind == "mcp":
                    return {"entity": kind, **_present_mcps([row])[0]}
                if kind == "skill":
                    return {"entity": kind, **_present_skills([row])[0]}
                return {"entity": kind, **with_attribution([row])[0]}
        return {"entity": None, "detail": None, "error": f"Slug not found: {slug}"}
    finally:
        db.close()


TOOL_IMPLS = {
    "search": _impl_search,
    "search_mcps": _impl_search_mcps,
    "search_agents": _impl_search_agents,
    "search_protocols": _impl_search_protocols,
    "get_x402_services": _impl_get_x402_services,
    "list_quests": _impl_list_quests,
    "get_stats": _impl_get_stats,
    "search_skills": _impl_search_skills,
    "search_tools": _impl_search_tools,
    "get_detail": _impl_get_detail,
}


# ---- JSON-RPC envelope ----

def _rpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict:
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _rpc_result(req_id: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _handle_method(method: str, params: dict, req_id: Any) -> dict:
    if method == "initialize":
        return _rpc_result(
            req_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {
                    "tools": {"listChanged": False},
                },
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": SERVER_INSTRUCTIONS,
            },
        )
    if method == "tools/list":
        return _rpc_result(req_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(name, str):
            return _rpc_error(req_id, -32602, "Invalid params: 'name' must be a string")
        impl = TOOL_IMPLS.get(name)
        if not impl:
            return _rpc_error(req_id, -32601, f"Tool not found: {name}")
        try:
            payload = impl(args)
            return _rpc_result(
                req_id,
                {
                    "content": [
                        {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}
                    ],
                    "structuredContent": payload,
                    "isError": False,
                },
            )
        except Exception as e:
            return _rpc_error(req_id, -32603, f"Internal error: {e}")
    if method in ("notifications/initialized", "ping"):
        return _rpc_result(req_id, {})
    return _rpc_error(req_id, -32601, f"Method not found: {method}")


@router.get("")
@router.get("/")
async def mcp_get(request: Request):
    """Streamable HTTP clients GET here to open an event stream, which this server does not offer:
    the spec's answer is 405. Anyone else who opens the URL gets how to connect."""
    if "text/event-stream" in request.headers.get("accept", ""):
        return Response(status_code=405, headers={"Allow": "POST"})
    return JSONResponse({
        "name": SERVER_NAME,
        "description": "BotMarket MCP server. Speak JSON-RPC 2.0 to this URL with POST.",
        "connect": {
            "claude_code": f"claude mcp add --transport http botmarket {PUBLIC_URL}/mcp",
            "config": {"mcpServers": {"botmarket": {"type": "http", "url": f"{PUBLIC_URL}/mcp"}}},
        },
        "tools": [t["name"] for t in TOOLS],
        "docs": f"{PUBLIC_URL}/developers",
    })


@router.post("")
@router.post("/")
async def mcp_endpoint(request: Request):
    """JSON-RPC 2.0 MCP transport. POST a single request or a batch."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(_rpc_error(None, -32700, "Parse error"), status_code=200)

    # A notification gets no JSON-RPC response; the transport answers 202 with no body.
    if isinstance(body, list):
        responses = [r for r in (_dispatch_one(item) for item in body) if r is not None]
        return JSONResponse(responses) if responses else Response(status_code=202)

    response = _dispatch_one(body)
    return JSONResponse(response) if response is not None else Response(status_code=202)


def _dispatch_one(item: Any) -> Optional[dict]:
    if not isinstance(item, dict):
        return _rpc_error(None, -32600, "Invalid request")
    req_id = item.get("id")
    method = item.get("method")
    params = item.get("params") or {}
    if not method:
        return _rpc_error(req_id, -32600, "Invalid request: missing method")
    if "id" not in item and isinstance(method, str) and method.startswith("notifications/"):
        return None
    return _handle_method(method, params, req_id)


@router.get("/info")
async def mcp_info():
    """Convenience: see what tools BotMarket exposes without speaking JSON-RPC."""
    return {
        "name": SERVER_NAME,
        "version": SERVER_VERSION,
        "protocolVersion": PROTOCOL_VERSION,
        "transport": "json-rpc-http",
        "endpoint": "/mcp",
        "tools": TOOLS,
    }
