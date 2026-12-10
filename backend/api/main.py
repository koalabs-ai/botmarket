"""BotMarket v3 — FastAPI sidecar.

Serves /v1/*, /mcp, /.well-known/*, /llms.txt, discovery files. The SvelteKit
frontend (port 8252) consumes /v1/* via same-origin Caddy in prod, or via
Vite proxy in dev.

This is intentionally JSON-only — HTML rendering lives in SvelteKit now.
"""

from __future__ import annotations

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, Response
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from . import access_log
from .scripts import traffic_rollup
from . import db as db_module
from .db import get_db
from .mcp_server import TOOLS as MCP_TOOLS, router as mcp_router
from .rate_limit import limiter
from .client_ip import client_ip as real_client_ip
from . import catalog, quality, registry_pr, skill_install, submission_review
from . import export as export_mod
from . import client_ip as client_ip_mod
from . import search as catalog_search
from . import health as health_mod
from .sources import REMOVED_SOURCES, catalog as sources_catalog, with_attribution
from .jobs import visible_job_boards

VERSION = "3.0.0"
PORT = int(os.getenv("BOTMARKET_API_PORT", "8251"))
BASE_URL = os.getenv("BOTMARKET_URL", "https://botmarket.bot")

# Swagger lives at /docs-api: the default /docs collides with the SPA's docs
# page (adapter-static serves the SPA route and shadows FastAPI's Swagger UI).
# ReDoc is disabled — one interactive API-docs surface is enough.
app = FastAPI(
    title="BotMarket",
    version=VERSION,
    openapi_url="/openapi.json",
    docs_url="/docs-api",
    redoc_url=None,
    openapi_tags=[
        {"name": "search", "description": "Unified search + autocomplete."},
        {"name": "skills", "description": "Agent skills."},
        {"name": "rankings", "description": "Top-10 ranked lists."},
        {"name": "health", "description": "Fleet health rollup."},
        {"name": "x402-services", "description": "x402 payment services."},
        {"name": "submissions", "description": "Directory submissions (agent/MCP/x402)."},
    ],
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "HEAD", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Next-Offset"],
)


@app.middleware("http")
async def access_log_mw(request: Request, call_next):
    return await access_log.log_middleware(request, call_next)


@app.middleware("http")
async def add_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    # Payment hints + canonical rate-limit headers on /v1/* and /mcp.
    if path.startswith("/v1") or path.startswith("/mcp"):
        response.headers["X-Payment-Optional"] = "x402,mtp"
        response.headers["X-Tip-URL"] = f"{BASE_URL}/payments"
        response.headers["X-RateLimit-Limit-Second"] = "10"
        response.headers["X-RateLimit-Limit-Minute"] = "100"
        response.headers["X-RateLimit-Limit-Hour"] = "1000"
        response.headers.setdefault("Cache-Control", "public, max-age=60")
    # AI discoverability.
    response.headers["X-Robots-Tag"] = "index, follow, max-snippet:-1, max-image-preview:large"
    return response


# Mount MCP router under /mcp.
app.include_router(mcp_router, prefix="/mcp", tags=["mcp"])
from .review_page import router as review_router  # noqa: E402
app.include_router(review_router)


# ---------- Stats ----------


MCP_LIST_SELECT = (
    "SELECT id, slug, name, description, url, github_url, category, "
    "pricing_model, tags, install_command, install_kind, install_needs, stars_scope, repo_status, author, stars, "
    "source, sources, status, created_at, ingested_at, language, license, is_open, pushed_at, "
    "forks, downloads_weekly "
    "FROM mcp_servers WHERE id IN "
)


def present_mcps(rows) -> list:
    return [quality.present_mcp(d) for d in with_attribution(rows)]


def _compute_stats(db) -> dict:
    out = {
        "agents": int(
            db.execute("SELECT COUNT(*) FROM agents WHERE status='active'").fetchone()[0]
        ),
        # What a visitor can browse. *_indexed also counts the rows we hide by default
        # (duplicates, listings with no link to the project): see api/quality.py.
        "mcps": int(
            db.execute("SELECT COUNT(*) FROM mcp_servers WHERE status='active' AND listed=1").fetchone()[0]
        ),
        "mcps_indexed": int(
            db.execute("SELECT COUNT(*) FROM mcp_servers WHERE status='active'").fetchone()[0]
        ),
        "mcps_installable": int(
            db.execute(
                "SELECT COUNT(*) FROM mcp_servers WHERE status='active' AND listed=1 "
                "AND install_kind IS NOT NULL AND install_kind != 'source'"
            ).fetchone()[0]
        ),
        "tools": int(
            db.execute("SELECT COUNT(*) FROM tools WHERE status='active'").fetchone()[0]
        ),
        "frameworks": int(db.execute("SELECT COUNT(*) FROM frameworks").fetchone()[0]),
        "protocols": int(db.execute("SELECT COUNT(*) FROM protocols").fetchone()[0]),
        "skills": int(db.execute("SELECT COUNT(*) FROM skills WHERE listed=1").fetchone()[0]),
        "skills_indexed": int(db.execute("SELECT COUNT(*) FROM skills").fetchone()[0]),
        "x402_services": int(
            db.execute(
                "SELECT COUNT(*) FROM x402_services WHERE status='active'"
            ).fetchone()[0]
        ),
    }
    # Quests count (table may not exist yet pre-Phase 5).
    try:
        out["quests"] = int(
            db.execute("SELECT COUNT(*) FROM quests WHERE status='active'").fetchone()[0]
        )
    except Exception:
        out["quests"] = 0
    return out


# /v1/stats runs ~10 COUNT(*) over the full catalog (255k+ mcp_servers rows post 15-nov swap),
# which made it ~620ms on every call. The counts only move on ingest/quality_pass writes, so we
# prefer invalidating on the DB file's own mtime: every request opens and closes its own
# short-lived connection (api/db.py's get_db()), and in WAL mode the last connection to close
# checkpoints and touches the main file's mtime, making a write visible here without us polling
# row counts. But that checkpoint-on-last-close is NOT guaranteed under concurrent traffic — if
# another connection is open at the moment a writer closes, no checkpoint happens, and the
# default wal_autocheckpoint threshold (1000 pages) means a small write may not force one either.
# So mtime alone could leave stats stale indefinitely. A TTL is the backstop: it forces a refresh
# at most _STATS_CACHE_TTL_S after the last compute even if mtime never moved, while still letting
# a real mtime change (the common case) invalidate sooner. (PRAGMA data_version looked like the
# obvious choice, but measured wrong: a brand-new connection's first read of it does not reflect
# commits made by other short-lived connections since — it only tracks changes *that same
# connection* observes afterwards — which is exactly our per-request pattern, so it would never
# invalidate here.)
_STATS_CACHE_TTL_S = 5.0
# Keyed on DB_PATH since tests/perf_audit point different processes at different db files.
_stats_cache: dict[str, tuple[Optional[int], float, dict]] = {}


@app.get("/v1/stats")
@limiter.limit("60/minute")
async def v1_stats(request: Request):
    db_path = db_module.DB_PATH
    try:
        mtime_ns = os.stat(db_path).st_mtime_ns
    except OSError:
        mtime_ns = None
    now = time.monotonic()
    cached = _stats_cache.get(db_path)
    if cached is not None:
        cached_mtime, cached_at, cached_value = cached
        if cached_mtime == mtime_ns and now - cached_at < _STATS_CACHE_TTL_S:
            return cached_value
    db = get_db()
    try:
        out = _compute_stats(db)
    finally:
        db.close()
    _stats_cache.clear()  # only the current DB path is ever worth keeping
    _stats_cache[db_path] = (mtime_ns, now, out)
    return out


@app.get("/v1/stats/traffic", tags=["health"], summary="Public traffic aggregates (daily rollup)")
@limiter.limit("60/minute")
async def v1_stats_traffic(request: Request, days: int = Query(default=30, le=365)):
    """Public, aggregate-only traffic stats from the traffic_daily rollup
    (populated by the T0.2 daily job). No PII, no raw log lines — just counts,
    split by human/bot/koa-internal/api/mcp. Gracefully returns zeros when the
    rollup table has not been created yet."""
    db = get_db()
    try:
        check = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='traffic_daily'"
        ).fetchone()
        if not check:
            return {
                "enabled": False,
                "days": days,
                "total": 0,
                "by_day": [],
                "totals": {"human": 0, "bot": 0, "koa": 0, "api": 0, "mcp": 0},
            }
        rows = db.execute(
            "SELECT day, human, bot, koa, api, mcp, total FROM traffic_daily "
            "WHERE day >= date('now', ?) ORDER BY day",
            (f'-{int(days)} days',),
        ).fetchall()
        by_day = [
            {
                "day": r["day"],
                "human": int(r["human"] or 0),
                "bot": int(r["bot"] or 0),
                "koa": int(r["koa"] or 0),
                "api": int(r["api"] or 0),
                "mcp": int(r["mcp"] or 0),
                "total": int(r["total"] or 0),
            }
            for r in rows
        ]
        totals = {
            key: sum(d[key] for d in by_day) for key in ("human", "bot", "koa", "api", "mcp")
        }
        return {
            "enabled": True,
            "days": days,
            "total": sum(totals.values()),
            "totals": totals,
            "by_day": by_day,
        }
    finally:
        db.close()


# ---------- MCPs ----------


@app.get("/v1/mcps")
@limiter.limit("100/minute")
async def v1_mcps(
    request: Request,
    response: Response,
    q: Optional[str] = None,
    category: Optional[str] = None,
    pricing: Optional[str] = None,
    tag: Optional[str] = None,
    language: Optional[str] = None,
    license: Optional[str] = None,
    is_open: Optional[bool] = Query(default=None, alias="open"),
    updated_days: Optional[int] = Query(default=None, ge=1, le=3650),
    sort: Optional[str] = Query(default=None, pattern=catalog.SORT_PATTERNS["mcps"]),
    include_hidden: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """MCP servers. Pagination: X-Total-Count and, while more rows exist, X-Next-Offset.

    With `q` and no `sort`, best match first. Duplicates and listings with no way to reach the
    project are left out unless `include_hidden=true`. Every row carries `install`.
    """
    db = get_db()
    try:
        where, params = ["status='active'"], []
        if not include_hidden:
            where.append("listed=1")
        extra_where, extra_params = catalog.mcp_where(
            category=category, pricing=pricing, tag=tag, language=language, license=license,
            is_open=is_open, updated_days=updated_days,
        )
        where += extra_where
        params += extra_params
        order = catalog.order_by("mcps", sort, "stars")
        if q:
            ids, total = catalog_search.search_ids(
                db, "mcps", q, where, params, limit, offset, order=order if sort else None
            )
        else:
            clause = " AND ".join(where)
            # Aliased "t" to match the order_by()/mcp_where() SQL, which qualifies the
            # columns mcp_servers_fts also indexes (name/category/tags) for the q-search path.
            total = db.execute("SELECT COUNT(*) FROM mcp_servers t WHERE " + clause, params).fetchone()[0]
            # Sort ids first, then read the rows: sorting 135k rows with their text columns
            # took 3.9 s at offset 100000, and this API runs on one worker.
            ids = [r[0] for r in db.execute(
                "SELECT t.id FROM mcp_servers t WHERE " + clause + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )]
        rows = catalog_search.fetch_in_order(db, MCP_LIST_SELECT, ids)
        catalog.set_page_headers(response, total, offset, len(rows))
        return present_mcps(rows)
    finally:
        db.close()


@app.get("/v1/mcp/{slug}")
@limiter.limit("200/minute")
async def v1_mcp(request: Request, slug: str):
    db = get_db()
    try:
        # 'hidden' = withdrawn at the author's request; 'deprecated' stays reachable.
        row = db.execute(
            "SELECT * FROM mcp_servers WHERE slug = ? AND COALESCE(status, '') != 'hidden'",
            (slug,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="MCP not found")
        return present_mcps([row])[0]
    finally:
        db.close()


# ---------- Bots (MCP servers with live filters + sort) ----------


@app.get("/api/bots")
@limiter.limit("100/minute")
async def api_bots(
    request: Request,
    categoria: Optional[str] = None,
    lenguaje: Optional[str] = None,
    licencia: Optional[str] = None,
    uso_abierto: Optional[bool] = None,
    actualizado_dias: Optional[int] = None,
    orden: Optional[str] = Query(default=None, pattern="^(populares|recientes|estrellas)$"),
):
    """List MCP servers with server-side filters and sort.

    Query params:
      - categoria: category slug (exact match)
      - lenguaje: programming language (exact match, e.g. python, typescript)
      - licencia: license identifier (exact match, e.g. mit, apache-2.0)
      - uso_abierto: 1/true/0/false — filter by is_open
      - actualizado_dias: only items updated within N days (vs pushed_at)
      - orden: populares | recientes | estrellas (default: estrellas)

    Returns 200 with a JSON list; empty list for non-matching filters.
    """
    db = get_db()
    try:
        where_clauses, params = ["status='active'"], []

        if categoria:
            where_clauses.append("category = ?")
            params.append(categoria)

        if lenguaje:
            where_clauses.append("language = ?")
            params.append(lenguaje)

        if licencia:
            where_clauses.append("license = ?")
            params.append(licencia)

        if uso_abierto is not None:
            val = 1 if uso_abierto in (True, 1, "1", "true", "True") else 0
            where_clauses.append("is_open = ?")
            params.append(val)

        if actualizado_dias is not None and actualizado_dias > 0:
            cutoff = (
                datetime.now(timezone.utc) - timedelta(days=int(actualizado_dias))
            ).isoformat()
            where_clauses.append("pushed_at >= ?")
            params.append(cutoff)

        order = "stars DESC"
        if orden == "populares":
            order = "COALESCE(stars, 0) DESC, COALESCE(downloads_weekly, 0) DESC"
        elif orden == "recientes":
            order = "pushed_at DESC NULLS LAST"
        elif orden == "estrellas":
            order = "stars DESC"
        # else: keep default order (stars DESC) for safety

        sql = (
            "SELECT id, slug, name, description, url, github_url, category, language, "
            "license, stars, is_open, pushed_at, source, sources, status, created_at "
            "FROM mcp_servers WHERE "
            + " AND ".join(where_clauses)
            + f" ORDER BY {order} LIMIT 100"
        )
        rows = db.execute(sql, params).fetchall()
        return with_attribution(rows)
    finally:
        db.close()


# ---------- Agents ----------


@app.get("/v1/agents")
@limiter.limit("100/minute")
async def v1_agents(
    request: Request,
    response: Response,
    q: Optional[str] = None,
    category: Optional[str] = None,
    health: Optional[str] = None,
    protocol: Optional[str] = Query(default=None, pattern="^(a2a|web)$"),
    pricing: Optional[str] = None,
    tag: Optional[str] = None,
    language: Optional[str] = None,
    license: Optional[str] = None,
    is_open: Optional[bool] = Query(default=None, alias="open"),
    updated_days: Optional[int] = Query(default=None, ge=1, le=3650),
    sort: Optional[str] = Query(default=None, pattern=catalog.SORT_PATTERNS["agents"]),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """Agents. Pagination: X-Total-Count and, while more rows exist, X-Next-Offset."""
    db = get_db()
    try:
        where, params = ["status='active'"], []
        if category:
            where.append("t.category = ?")
            params.append(category)
        if health in ("up", "down"):
            where.append("t.health_ok = ?")
            params.append(1 if health == "up" else 0)
        if protocol:
            where.append("t.protocol = ?")
            params.append(protocol)
        if pricing:
            where.append("t.pricing_model = ?")
            params.append(pricing)
        if tag:
            where.append("',' || COALESCE(t.tags, '') || ',' LIKE ?")
            params.append(f"%,{tag.strip().lower()},%")
        catalog.add_filters(
            where, params, language=language, license=license, is_open=is_open, updated_days=updated_days,
            prefix="t.",
        )
        select = (
            "SELECT id, slug, name, description, url, icon_url, category, protocol, "
            "pricing_model, tags, skills_count, health_ok, health_latency_ms, health_checked_at, "
            "is_verified, is_featured, source, sources, language, license, is_open, pushed_at, "
            "stars, forks "
            "FROM agents WHERE id IN "
        )
        order = catalog.order_by("agents", sort, "featured")
        if q:
            ids, total = catalog_search.search_ids(
                db, "agents", q, where, params, limit, offset, order=order if sort else None
            )
        else:
            clause = " AND ".join(where)
            total = db.execute("SELECT COUNT(*) FROM agents t WHERE " + clause, params).fetchone()[0]
            ids = [r[0] for r in db.execute(
                "SELECT t.id FROM agents t WHERE " + clause + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )]
        rows = catalog_search.fetch_in_order(db, select, ids)
        catalog.set_page_headers(response, total, offset, len(rows))
        return with_attribution(rows)
    finally:
        db.close()


@app.get("/v1/agents/health-history")
@limiter.limit("100/minute")
async def v1_agents_health_history(
    request: Request,
    slugs: str = Query(description="comma-separated agent slugs, at most 80"),
    days: int = Query(default=7, ge=1, le=90),
):
    """Recorded daily uptime per agent, newest day first.

    This reads `agent_health_daily`, which is written by the probe roll-up — so it
    is history that was actually measured, never interpolated. The days returned are
    the most recent days THAT HAVE ROWS, which is not necessarily the last `days`
    calendar days: when probing has a gap the gap is simply absent, and the caller
    labels the range from the `day` values it gets back. `through` is the newest day
    present across the agents asked for, or null when none of them has any history.
    """
    wanted = [s for s in (p.strip() for p in slugs.split(",")) if s][:80]
    if not wanted:
        raise HTTPException(status_code=422, detail="slugs is required")
    db = get_db()
    try:
        placeholders = ",".join("?" * len(wanted))
        rows = db.execute(
            "SELECT agent_slug, day, probes, ok, avg_latency_ms FROM agent_health_daily "
            f"WHERE agent_slug IN ({placeholders}) ORDER BY agent_slug, day DESC",
            wanted,
        ).fetchall()
        history: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            bucket = history.setdefault(r["agent_slug"], [])
            if len(bucket) >= days:
                continue
            probes = int(r["probes"] or 0)
            ok = int(r["ok"] or 0)
            bucket.append({
                "day": r["day"],
                "probes": probes,
                "ok": ok,
                # None, not 0: "we ran no probe" and "every probe failed" are
                # different facts and the chart has to be able to tell them apart.
                "uptime": round(ok / probes, 4) if probes else None,
                "avg_latency_ms": r["avg_latency_ms"],
            })
        through = max((b[0]["day"] for b in history.values() if b), default=None)
        return {"days": days, "through": through, "history": history}
    finally:
        db.close()


@app.get("/v1/agent/{slug}")
@limiter.limit("200/minute")
async def v1_agent(request: Request, slug: str):
    db = get_db()
    try:
        # 'hidden' = withdrawn at the author's request; 'deprecated' stays reachable.
        row = db.execute(
            "SELECT * FROM agents WHERE slug = ? AND COALESCE(status, '') != 'hidden'",
            (slug,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Agent not found")
        return with_attribution([row])[0]
    finally:
        db.close()


# ---------- Protocols ----------


@app.get("/v1/protocols")
@limiter.limit("100/minute")
async def v1_protocols(request: Request, kind: Optional[str] = None, q: Optional[str] = None):
    db = get_db()
    try:
        where, params = [], []
        if kind:
            where.append("kind = ?")
            params.append(kind)
        if q:
            where.append("(name LIKE ? OR summary LIKE ? OR slug LIKE ?)")
            params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
        sql = "SELECT * FROM protocols"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY name"
        rows = db.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        db.close()


@app.get("/v1/protocol/{slug}")
@limiter.limit("200/minute")
async def v1_protocol(request: Request, slug: str):
    db = get_db()
    try:
        row = db.execute("SELECT * FROM protocols WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Protocol not found")
        return dict(row)
    finally:
        db.close()


# ---------- x402 services (payments) ----------


@app.get("/v1/services")
@limiter.limit("100/minute")
async def v1_services(
    request: Request,
    q: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = Query(default=100, le=500),
):
    db = get_db()
    try:
        where, params = ["status='active'"], []
        if q:
            where.append("(name LIKE ? OR description LIKE ?)")
            params.extend([f"%{q}%", f"%{q}%"])
        if category:
            where.append("category = ?")
            params.append(category)
        sql = (
            "SELECT id, slug, name, description, url, category, wallet, network, "
            "price, currency, provider, protocol, source, sources "
            "FROM x402_services WHERE " + " AND ".join(where)
            # Most-used first: the Coinbase bazaar brings ~15k endpoints.
            + " ORDER BY COALESCE(calls_30d, 0) DESC, name LIMIT ?"
        )
        params.append(limit)
        rows = db.execute(sql, params).fetchall()
        return with_attribution(rows)
    finally:
        db.close()


@app.get("/v1/service/{slug}", tags=["x402-services"], summary="x402 service detail by slug")
@limiter.limit("200/minute")
async def v1_service(request: Request, slug: str):
    db = get_db()
    try:
        row = db.execute(
            "SELECT * FROM x402_services WHERE slug = ?", (slug,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Service not found")
        return with_attribution([row])[0]
    finally:
        db.close()


# ---------- Tools / frameworks ----------


@app.get("/v1/tools")
@limiter.limit("100/minute")
async def v1_tools(
    request: Request,
    response: Response,
    q: Optional[str] = None,
    category: Optional[str] = None,
    sort: Optional[str] = Query(default=None, pattern=catalog.SORT_PATTERNS["tools"]),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """Tools. Pagination: X-Total-Count and, while more rows exist, X-Next-Offset."""
    db = get_db()
    try:
        where, params = ["status='active'"], []
        if category:
            where.append("category = ?")
            params.append(category)
        order = catalog.order_by("tools", sort, "name")
        if q:
            ids, total = catalog_search.search_ids(
                db, "tools", q, where, params, limit, offset, order=order if sort else None
            )
        else:
            clause = " AND ".join(where)
            total = db.execute("SELECT COUNT(*) FROM tools WHERE " + clause, params).fetchone()[0]
            ids = [r[0] for r in db.execute(
                "SELECT id FROM tools WHERE " + clause + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )]
        rows = catalog_search.fetch_in_order(db, "SELECT * FROM tools WHERE id IN ", ids)
        catalog.set_page_headers(response, total, offset, len(rows))
        return with_attribution(rows)
    finally:
        db.close()


@app.get("/v1/frameworks")
@limiter.limit("100/minute")
async def v1_frameworks(
    request: Request,
    q: Optional[str] = None,
    language: Optional[str] = None,
    limit: int = Query(default=50, le=200),
):
    db = get_db()
    try:
        where, params = [], []
        if q:
            where.append("(name LIKE ? OR description LIKE ?)")
            params.extend([f"%{q}%", f"%{q}%"])
        if language:
            where.append("language = ?")
            params.append(language)
        sql = "SELECT * FROM frameworks"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY stars DESC, name LIMIT ?"
        params.append(limit)
        return with_attribution(db.execute(sql, params).fetchall())
    finally:
        db.close()


# ---------- Categories (facets) ----------


@app.get("/v1/categories", tags=["search"], summary="Category facets with per-entity counts")
@limiter.limit("100/minute")
async def v1_categories(request: Request):
    """Every row in `categories` with live counts of active mcps/agents/tools
    whose `category` matches the slug. Ordered by total count DESC so the
    frontend filter chips surface the busiest facets first."""
    db = get_db()
    try:
        counts: dict[str, dict[str, int]] = {}
        for table, key in (
            ("mcp_servers", "mcps"),
            ("agents", "agents"),
            ("tools", "tools"),
        ):
            shown = "status='active' AND listed=1" if table == "mcp_servers" else "status='active'"
            rows = db.execute(
                f"SELECT category, COUNT(*) AS n FROM {table} WHERE {shown} GROUP BY category"
            ).fetchall()
            for row in rows:
                counts.setdefault(row["category"], {})[key] = row["n"]
        out = []
        for c in db.execute("SELECT slug, entity_type FROM categories").fetchall():
            cc = counts.get(c["slug"], {})
            out.append(
                {
                    "slug": c["slug"],
                    "entity_type": c["entity_type"],
                    "counts": {
                        "mcps": cc.get("mcps", 0),
                        "agents": cc.get("agents", 0),
                        "tools": cc.get("tools", 0),
                    },
                }
            )
        out.sort(key=lambda r: sum(r["counts"].values()), reverse=True)
        return out
    finally:
        db.close()


# ---------- Tags (use-case facets) ----------


@app.get("/v1/tags", tags=["search"], summary="Top use-case tags with counts")
@limiter.limit("100/minute")
async def v1_tags(
    request: Request,
    kind: str = Query(default="mcps", pattern="^(mcps|agents)$"),
    limit: int = Query(default=20, le=100),
):
    """Top-N use-case tags across active mcps or agents, as [{tag, count}]
    ordered by count DESC (then tag ASC). Tags are comma-separated lowercase
    strings on the entity rows (seeded by scripts/seed_tags.py)."""
    table = {"mcps": "mcp_servers", "agents": "agents"}[kind]
    db = get_db()
    try:
        rows = db.execute(
            f"SELECT tags FROM {table} WHERE status='active' AND tags IS NOT NULL"
            + (" AND listed=1" if table == "mcp_servers" else "")
        ).fetchall()
        counts: Counter[str] = Counter()
        for row in rows:
            for tag in (row["tags"] or "").split(","):
                tag = tag.strip()
                if tag:
                    counts[tag] += 1
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
        return [{"tag": tag, "count": n} for tag, n in ordered]
    finally:
        db.close()


@app.get("/v1/facets", tags=["search"], summary="Language and licence values that exist, with counts")
@limiter.limit("100/minute")
async def v1_facets(
    request: Request,
    kind: str = Query(default="mcps", pattern="^(mcps|agents|skills)$"),
    protocol: Optional[str] = Query(default=None, pattern="^(a2a|web)$"),
):
    db = get_db()
    try:
        return catalog.facets(db, kind, protocol=protocol)
    finally:
        db.close()


# One window-function scan over the whole MCP table per request is too much for a
# home page, and the catalog only changes with the weekly ingest.
_TOP_BY_CATEGORY_TTL = 600.0
_top_by_category_cache: tuple[float, list] = (0.0, [])


@app.get("/v1/top-by-category", tags=["rankings"], summary="Most-starred MCPs in the largest categories")
@limiter.limit("100/minute")
async def v1_top_by_category(request: Request):
    """[{category, count, top: [{slug, name, description, stars}]}], biggest category first.

    `general` is left out: it is what the classifier could not place, not a topic.
    Rows from sources BotMarket no longer uses (REMOVED_SOURCES) are not promoted here.
    Ranked on rank_stars, so a server is not promoted for its parent monorepo's stars.
    """
    global _top_by_category_cache
    fetched_at, cached = _top_by_category_cache
    if cached and time.monotonic() - fetched_at < _TOP_BY_CATEGORY_TTL:
        return cached
    db = get_db()
    try:
        removed = [r["label"] for r in REMOVED_SOURCES]
        marks = ",".join("?" * len(removed))
        allowed = f"status='active' AND listed=1 AND COALESCE(source, '') NOT IN ({marks})"
        # The count is what the card links to (/mcps?category=...), so it spans every active row.
        cats = db.execute(
            "SELECT category, COUNT(*) AS n FROM mcp_servers WHERE status='active' AND listed=1 "
            "AND category IS NOT NULL AND category NOT IN ('', 'general') "
            "GROUP BY category ORDER BY n DESC, category LIMIT 6"
        ).fetchall()
        out = []
        for c in cats:
            rows = db.execute(
                f"SELECT slug, name, description, stars FROM mcp_servers WHERE {allowed} "
                "AND category = ? ORDER BY COALESCE(rank_stars, stars) DESC, name, id LIMIT 40",
                [*removed, c["category"]],
            ).fetchall()
            top: dict[int, dict] = {}
            for r in rows:
                top.setdefault(r["stars"], dict(r))
            if top:
                out.append({"category": c["category"], "count": c["n"], "top": list(top.values())[:3]})
    finally:
        db.close()
    _top_by_category_cache = (time.monotonic(), out)
    return out


# ---------- Skills ----------


@app.get("/v1/skills", tags=["skills"], summary="Agent skills (flat list, join with owning agent)")
@limiter.limit("100/minute")
async def v1_skills(
    request: Request,
    response: Response,
    q: Optional[str] = None,
    agent: Optional[str] = None,
    pricing: Optional[str] = None,
    language: Optional[str] = None,
    license: Optional[str] = None,
    is_open: Optional[bool] = Query(default=None, alias="open"),
    updated_days: Optional[int] = Query(default=None, ge=1, le=3650),
    sort: Optional[str] = Query(default=None, pattern=catalog.SORT_PATTERNS["skills"]),
    include_hidden: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    """Agent skills — flat list joined with the owning agent.

    `pricing=free|paid|freemium|unknown` filters like /v1/mcps; a skill with no
    stored pricing_model counts as `free` (every skill is free today).
    Pagination: X-Total-Count and, while more rows exist, X-Next-Offset.
    Detail and install instructions: GET /v1/skill/{slug} and
    GET /v1/skill/{slug}/preview (see api/skill_install.py).
    """
    db = get_db()
    try:
        where, params = ["1=1"], []
        # An agent's own capabilities are hidden from the catalog, not from that agent's list.
        if not include_hidden and not agent:
            where.append("s.listed=1")
        if agent:
            where.append("a.slug = ?")
            params.append(agent)
        if pricing:
            where.append("COALESCE(s.pricing_model, 'free') = ?")
            params.append(pricing)
        catalog.add_filters(
            where, params, language=language, license=license, is_open=is_open,
            updated_days=updated_days, prefix="s.",
        )
        source = "skills s LEFT JOIN agents a ON a.id = s.agent_id"
        select = (
            "SELECT s.id AS id, s.slug, s.name, s.description, s.tags, s.url, s.source, "
            "s.stars, s.stars_scope, s.created_at, s.language, s.license, s.is_open, s.pushed_at, "
            "COALESCE(s.pricing_model, 'free') AS pricing_model, "
            f"a.slug AS agent_slug, a.name AS agent_name FROM {source} WHERE s.id IN "
        )
        if q:
            # With a query, best match first unless a sort was asked for.
            order = catalog.order_by("skills", sort, "popular") if sort else None
            ids, total = catalog_search.search_ids(
                db, "skills", q, where, params, limit, offset, alias="s", from_sql=source, order=order
            )
        else:
            clause = " AND ".join(where)
            total = db.execute(f"SELECT COUNT(*) FROM {source} WHERE " + clause, params).fetchone()[0]
            order = catalog.order_by("skills", sort, "agent")
            ids = [r[0] for r in db.execute(
                f"SELECT s.id FROM {source} WHERE " + clause + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )]
        rows = catalog_search.fetch_in_order(db, select, ids)
        catalog.set_page_headers(response, total, offset, len(rows))
        out = with_attribution(rows)
        for d in out:
            d["install"] = skill_install.install_block(skill_install.classify(d.get("url"), d.get("slug") or ""))
        return out
    finally:
        db.close()


def _skill_row(db, slug: str):
    if not skill_install.valid_slug(slug):
        raise HTTPException(status_code=404, detail="Skill not found")
    row = db.execute(
        "SELECT s.id, s.slug, s.name, s.description, s.tags, s.url, s.source, s.stars, s.stars_scope, "
        "s.created_at, a.slug AS agent_slug, a.name AS agent_name "
        "FROM skills s LEFT JOIN agents a ON a.id = s.agent_id WHERE s.slug = ?",
        (slug,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Skill not found")
    return row


@app.get("/v1/skill/{slug}", tags=["skills"], summary="One skill + how to install it")
@limiter.limit("200/minute")
async def v1_skill(request: Request, slug: str):
    """Skill metadata plus copy-paste install instructions.

    BotMarket never hosts the skill body: the command points at the author's repo.
    Every skill is free (no price; the x402 hint header stays optional).
    """
    db = get_db()
    try:
        row = with_attribution([_skill_row(db, slug)])[0]
    finally:
        db.close()
    info = skill_install.classify(row.get("url"), slug)
    row["install"] = skill_install.install_block(info)
    row["free"] = True
    return row


@app.get("/v1/skill/{slug}/preview", tags=["skills"], summary="First 32 KB of the skill's SKILL.md")
@limiter.limit("30/minute")
async def v1_skill_preview(request: Request, slug: str):
    """Read-only preview fetched on demand from the author's repo (cached 5 min).

    Plain text, never HTML: render it as text. `found:false` is a normal answer
    (many listings are whole repos with no SKILL.md at the root).
    """
    db = get_db()
    try:
        row = _skill_row(db, slug)
    finally:
        db.close()
    info = skill_install.classify(row["url"], slug)
    out = await skill_install.fetch_preview(info.get("raw_url"))
    return {"slug": slug, "kind": info["kind"], "raw_url": info.get("raw_url"), **out}


# ---------- Sources (attribution) ----------


@app.get("/v1/sources", tags=["sources"], summary="Catalogs BotMarket gathers from, with counts")
@limiter.limit("30/minute")
async def v1_sources(request: Request):
    """Every public catalog BotMarket re-gathers, with how many records each
    contributed (as first source or as an extra source). BotMarket is a
    non-profit directory by KOA Labs; each record links back to its source."""
    db = get_db()
    try:
        counts: dict[str, int] = {}
        for table in ("mcp_servers", "agents", "skills", "x402_services", "tools", "frameworks"):
            cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
            if "source" not in cols:
                continue
            for r in db.execute(f"SELECT source, COUNT(*) AS n FROM {table} GROUP BY source"):
                key = r["source"] or "botmarket"
                counts[key] = counts.get(key, 0) + r["n"]
            if "sources" in cols:
                for r in db.execute(
                    f"SELECT j.value AS label, COUNT(*) AS n FROM {table}, json_each({table}.sources) j "
                    f"WHERE {table}.sources IS NOT NULL AND json_valid({table}.sources) "
                    f"AND j.value != COALESCE({table}.source, '') GROUP BY j.value"
                ):
                    counts[r["label"]] = counts.get(r["label"], 0) + r["n"]
        out = []
        for src in sources_catalog():
            out.append({**src, "records": counts.pop(src["label"], 0)})
        for label, n in counts.items():  # labels not in the registry still get credit
            out.append({"label": label, "name": "BotMarket" if label == "botmarket" else label,
                        "home": "https://botmarket.bot/sources" if label == "botmarket" else None,
                        "terms": None, "kind": "any", "records": n})
        return sorted(out, key=lambda x: -x["records"])
    finally:
        db.close()


# ---------- Public data export (JSONL / CSV dump) ----------


@app.get(
    "/v1/export",
    tags=["sources"],
    summary="Download the open catalog as JSONL or CSV",
)
@limiter.limit("30/minute")
async def v1_export(
    request: Request,
    kind: str = Query(default="mcps", pattern="^(mcps|agents|skills)$"),
    format: str = Query(default="jsonl", pattern="^(jsonl|csv)$"),
):
    """Public dump of one catalog kind: `?kind=mcps|agents|skills` and
    `?format=jsonl|csv` (JSONL by default).

    Only active, listed records are exported. Every record carries its
    `source` / `source_url` so the origin of the data can always be credited;
    the data licence is announced in the `X-Data-License` header.
    """
    db = get_db()
    try:
        recs = export_mod.records(db, kind)
    finally:
        db.close()
    if format == "csv":
        body = export_mod.to_csv(recs)
        media_type = "text/csv; charset=utf-8"
        filename = f"botmarket-{kind}.csv"
    else:
        body = export_mod.to_jsonl(recs)
        media_type = "application/x-ndjson; charset=utf-8"
        filename = f"botmarket-{kind}.jsonl"
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "X-Data-License": export_mod.META["license"],
            "X-Data-Attribution": export_mod.META["attribution"],
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


# ---------- AI jobs (curated boards) ----------


@app.get("/v1/jobs", tags=["sources"], summary="Curated job boards and feeds for AI engineers")
@limiter.limit("30/minute")
async def v1_jobs(request: Request):
    """Hand-curated pointers to where AI jobs get published (boards, RSS/JSON
    feeds, ATS public APIs). Static list — see api/jobs.py; staging boards
    (live=False) are not returned."""
    return visible_job_boards()


# ---------- Popularity (T2.1: stars + downloads + recencia, percentil por categoría) ----------


def popularity_score(
    stars: Optional[float],
    downloads_weekly: Optional[float],
    pushed_at: Optional[str],
    now: Optional[datetime] = None,
) -> float:
    """Popularity = stars + weekly downloads + recency (pushed_at).

    Monotonic: more stars, more downloads or a more recent push never
    lowers the score. Recency contributes 30..0, decaying with age in days.
    """
    now = now or datetime.now(timezone.utc)
    s = max(float(stars or 0), 0.0)
    d = max(float(downloads_weekly or 0), 0.0)
    recency = 0.0
    if pushed_at:
        try:
            ts = datetime.fromisoformat(str(pushed_at).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            days = max((now - ts).total_seconds() / 86400.0, 0.0)
            recency = 30.0 / (1.0 + days)
        except ValueError:
            pass
    return s + d + recency


def category_percentile(scores: list[float], value: float) -> float:
    """Percentile (0..100) of `value` within one category's scores."""
    if not scores:
        return 0.0
    below = sum(1 for s in scores if s < value)
    return 100.0 * below / len(scores)


def popularity_ranked(rows) -> list:
    """Attach `popularity` + per-category `popularity_percentile` to rows."""
    items = [dict(r) for r in rows]
    now = datetime.now(timezone.utc)
    for it in items:
        it["popularity"] = popularity_score(
            it.get("stars"), it.get("downloads_weekly"), it.get("pushed_at"), now=now
        )
    by_cat: dict[str, list[float]] = {}
    for it in items:
        by_cat.setdefault(it.get("category") or "general", []).append(it["popularity"])
    for it in items:
        cat = it.get("category") or "general"
        it["popularity_percentile"] = round(
            category_percentile(by_cat[cat], it["popularity"]), 2
        )
    items.sort(key=lambda it: (-it["popularity"], it.get("name") or ""))
    return items


# ---------- Rankings ----------


@app.get("/v1/rankings", tags=["rankings"], summary="Top-10 MCPs / agents / frameworks")
@limiter.limit("30/minute")
async def v1_rankings(request: Request):
    """Top-10 ranked lists. Ordering (deterministic, documented):

    - top_mcps: stars DESC (shared among the rows of one repo), name tiebreak.
    - top_agents: health_ok DESC (healthy first), then skills_count DESC,
      then health_latency_ms ASC (faster wins), name tiebreak.
    - top_frameworks: stars DESC, name tiebreak.
    """
    db = get_db()
    try:
        top_mcps = [
            dict(r)
            for r in db.execute(
                "SELECT slug, name, description, category, stars, stars_scope, url, github_url, source, sources "
                "FROM mcp_servers "
                "WHERE status='active' AND listed=1 ORDER BY COALESCE(rank_stars, stars) DESC, name LIMIT 10"
            ).fetchall()
        ]
        top_agents = [
            dict(r)
            for r in db.execute(
                "SELECT slug, name, description, category, skills_count, "
                "health_ok, health_latency_ms, is_verified, url, source, sources FROM agents "
                "WHERE status='active' ORDER BY health_ok DESC, skills_count DESC, "
                "health_latency_ms ASC, name LIMIT 10"
            ).fetchall()
        ]
        top_frameworks = [
            dict(r)
            for r in db.execute(
                "SELECT slug, name, description, language, stars, url, source, sources FROM frameworks "
                "ORDER BY stars DESC, name LIMIT 10"
            ).fetchall()
        ]
        return {
            "top_mcps": with_attribution(top_mcps),
            "top_agents": with_attribution(top_agents),
            "top_frameworks": with_attribution(top_frameworks),
        }
    finally:
        db.close()


# ---------- Health summary ----------


@app.get("/v1/health/summary", tags=["health"], summary="Fleet health rollup (up/down/stale)")
@limiter.limit("30/minute")
async def v1_health_summary(request: Request):
    """Fleet health rollup for active agents (populated by
    api/scripts/health_probe.py).

    stale = no check, or one older than its rotation allows (api/health.py):
    FRESH_H for agents probed hourly, DEAD_FRESH_H for long-dead agents
    probed once a day. Anything older means the agent stopped being probed
    (or the probe did). up/down only count fresh checks, so
    up + down + stale == agents_total.
    """
    db = get_db()
    try:
        stale_cond = health_mod.stale_condition()
        cut = health_mod.stale_params()
        row = db.execute(
            "SELECT COUNT(*) AS total, "
            f"SUM(CASE WHEN {stale_cond} THEN 1 ELSE 0 END) AS stale, "
            f"SUM(CASE WHEN NOT {stale_cond} AND health_ok = 1 THEN 1 ELSE 0 END) AS up, "
            f"SUM(CASE WHEN NOT {stale_cond} AND health_ok = 0 THEN 1 ELSE 0 END) AS down, "
            "MAX(health_checked_at) AS last_check_at "
            "FROM agents WHERE status='active'",
            cut * 3,
        ).fetchone()
        latencies = [
            r[0]
            for r in db.execute(
                "SELECT health_latency_ms FROM agents WHERE status='active' "
                "AND health_ok = 1 AND health_latency_ms IS NOT NULL "
                "ORDER BY health_latency_ms"
            ).fetchall()
        ]
        avg_latency = (
            int(sum(latencies) / len(latencies)) if latencies else None
        )
        p50_latency = latencies[len(latencies) // 2] if latencies else None
        return {
            "agents_total": int(row["total"] or 0),
            "up": int(row["up"] or 0),
            "down": int(row["down"] or 0),
            "stale": int(row["stale"] or 0),
            "avg_latency_ms": avg_latency,
            "p50_latency_ms": p50_latency,
            "last_check_at": row["last_check_at"],
        }
    finally:
        db.close()


# ---------- Quests (Phase 5 — table may not exist yet) ----------


@app.get("/v1/quests")
@limiter.limit("100/minute")
async def v1_quests(request: Request, status: Optional[str] = None):
    db = get_db()
    try:
        check = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='quests'"
        ).fetchone()
        if not check:
            return []
        sql = "SELECT * FROM quests"
        params: list = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += " ORDER BY created_at DESC"
        return [dict(r) for r in db.execute(sql, params).fetchall()]
    finally:
        db.close()


@app.get("/v1/quest/{slug}")
@limiter.limit("200/minute")
async def v1_quest(request: Request, slug: str):
    db = get_db()
    try:
        check = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='quests'"
        ).fetchone()
        if not check:
            raise HTTPException(status_code=404, detail="Quests not enabled yet")
        row = db.execute("SELECT * FROM quests WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Quest not found")
        return dict(row)
    finally:
        db.close()


@app.post("/v1/quest/{slug}/submit")
@limiter.limit("3/minute")  # extra-strict to deter spam
async def v1_quest_submit(
    request: Request,
    slug: str,
    payload: dict = Body(...),
):
    """Submit a completion. Manual review during sprint 1 — no auto-payouts.

    Payload (all optional, but at least one of submitter_identity/url is required):
      - submitter_identity: did, github handle, a2a agent URL, etc.
      - submitter_url: where the work lives
      - evidence_url: screenshot, signed manifest, proof URL
      - evidence_payload: arbitrary JSON proof
    """
    identity = (payload.get("submitter_identity") or "").strip()
    url = (payload.get("submitter_url") or "").strip()
    if not identity and not url:
        raise HTTPException(
            status_code=400,
            detail="Provide at least submitter_identity or submitter_url",
        )

    evidence_url = (payload.get("evidence_url") or "").strip()
    evidence_payload = payload.get("evidence_payload")
    if evidence_payload is not None:
        try:
            evidence_payload = (
                evidence_payload if isinstance(evidence_payload, str)
                else __import__("json").dumps(evidence_payload, ensure_ascii=False)
            )
        except Exception:
            raise HTTPException(status_code=400, detail="evidence_payload not serializable")

    db = get_db()
    try:
        quest = db.execute(
            "SELECT id, status, verification_mode FROM quests WHERE slug = ?",
            (slug,),
        ).fetchone()
        if not quest:
            raise HTTPException(status_code=404, detail="Quest not found")
        if quest["status"] not in ("active", "experimental"):
            raise HTTPException(status_code=409, detail=f"Quest is {quest['status']}")

        # Auto-validate + open PR for ceiba-replication quest when a URL is provided.
        # On success we record the PR URL as evidence and set status=auto_validated.
        # On failure we still record the submission as pending (manual review).
        auto_status = "pending"
        auto_message = (
            "Submission received. Manual review during sprint 1 — expect a response "
            "within a few days."
        )
        pr_url: str | None = None
        validation_errors: list[str] = []

        if slug == "ceiba-replication" and url:
            manifest, errors = await registry_pr.fetch_and_validate(url)
            if errors:
                validation_errors = errors
                auto_status = "rejected"
                auto_message = (
                    "Submission rejected: ceiba.json manifest did not validate. "
                    "Fix the errors and re-submit."
                )
            elif manifest and registry_pr.is_enabled():
                pr_url, err = await registry_pr.open_pr(manifest, url, identity)
                if pr_url:
                    auto_status = "auto_validated"
                    auto_message = (
                        f"Manifest validated. Pull request opened: {pr_url}. "
                        "When it merges, your ceiba goes live in the registry."
                    )
                else:
                    validation_errors = [err or "unknown PR error"]
                    auto_message = (
                        "Manifest validated but the auto-PR failed; saved for manual "
                        "review. Reason: " + (err or "unknown")
                    )

        if pr_url and not evidence_url:
            evidence_url = pr_url
        if validation_errors:
            extra = __import__("json").dumps({"validation_errors": validation_errors})
            evidence_payload = (
                (evidence_payload + " | " + extra) if evidence_payload else extra
            )

        client_ip = (real_client_ip(request) or None)
        cur = db.execute(
            "INSERT INTO quest_completions("
            "quest_id, submitter_identity, submitter_url, evidence_url, "
            "evidence_payload, status, ip_address"
            ") VALUES (?, ?, ?, ?, ?, ?, ?)",
            (quest["id"], identity or None, url or None, evidence_url or None,
             evidence_payload, auto_status, client_ip),
        )
        db.commit()
        completion_id = cur.lastrowid
        return {
            "ok": auto_status != "rejected",
            "completion_id": completion_id,
            "status": auto_status,
            "verification_mode": quest["verification_mode"],
            "pr_url": pr_url,
            "validation_errors": validation_errors,
            "message": auto_message,
        }
    finally:
        db.close()


@app.get("/v1/quest/{slug}/completions")
@limiter.limit("60/minute")
async def v1_quest_completions(request: Request, slug: str, limit: int = Query(default=50, le=200)):
    """Public feed of completions (with PII redacted) — transparency for the network."""
    db = get_db()
    try:
        quest = db.execute("SELECT id FROM quests WHERE slug = ?", (slug,)).fetchone()
        if not quest:
            raise HTTPException(status_code=404, detail="Quest not found")
        rows = db.execute(
            "SELECT id, submitter_identity, submitter_url, evidence_url, "
            "status, payout_tx, created_at, reviewed_at "
            "FROM quest_completions WHERE quest_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (quest["id"], limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        db.close()


@app.get("/v1/quest/{slug}/stats")
@limiter.limit("60/minute")
async def v1_quest_stats(request: Request, slug: str):
    """Aggregate counters for a quest — submits, status breakdown, time bounds."""
    db = get_db()
    try:
        quest = db.execute(
            "SELECT id, title FROM quests WHERE slug = ?", (slug,)
        ).fetchone()
        if not quest:
            raise HTTPException(status_code=404, detail="Quest not found")
        by_status = {
            r["status"]: int(r["n"])
            for r in db.execute(
                "SELECT status, COUNT(*) AS n FROM quest_completions "
                "WHERE quest_id = ? GROUP BY status",
                (quest["id"],),
            ).fetchall()
        }
        total = sum(by_status.values())
        bounds = db.execute(
            "SELECT MIN(created_at) AS first_at, MAX(created_at) AS last_at "
            "FROM quest_completions WHERE quest_id = ?",
            (quest["id"],),
        ).fetchone()
        return {
            "quest": {"slug": slug, "title": quest["title"]},
            "total": total,
            "by_status": {
                "pending": by_status.get("pending", 0),
                "verified": by_status.get("verified", 0),
                "rejected": by_status.get("rejected", 0),
                "paid": by_status.get("paid", 0),
            },
            "first_submit_at": bounds["first_at"],
            "last_submit_at": bounds["last_at"],
        }
    finally:
        db.close()


# ---------- Submissions (Phase F4 — generalized registry submit) ----------


_SUBMIT_KINDS = ("agent", "mcp", "service")


def _ensure_submissions_table(db) -> None:
    """Idempotent — manual-review queue for /v1/submit when no Forgejo PR."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS submissions("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "kind TEXT NOT NULL, "
        "url TEXT NOT NULL, "
        "payload_json TEXT, "
        "status TEXT NOT NULL DEFAULT 'pending_review', "
        "contact TEXT, "
        "ip_address TEXT, "
        "created_at TEXT DEFAULT (datetime('now'))"
        ")"
    )
    # Hygiene columns (18-nov-2026): dedupe key + review trail. Idempotent.
    cols = {r[1] for r in db.execute("PRAGMA table_info(submissions)")}
    for col in ("url_norm", "review_reason", "reviewed_at"):
        if col not in cols:
            db.execute(f"ALTER TABLE submissions ADD COLUMN {col} TEXT")
    pending = db.execute(
        "SELECT id, url FROM submissions WHERE url_norm IS NULL"
    ).fetchall()
    if pending:
        db.executemany(
            "UPDATE submissions SET url_norm=? WHERE id=?",
            [(submission_review.normalize_url(r[1]), r[0]) for r in pending],
        )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_submissions_url_norm ON submissions(url_norm)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_submissions_created ON submissions(created_at)"
    )
    db.commit()


def _ensure_category_facets(db) -> None:
    """Idempotent startup migration for the facet catalog (T-1.1):
    index mcp_servers.category for the /v1/categories counts, and normalize
    agents.protocol to lowercase ('A2A'/'MCP' legacy rows)."""
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_mcp_servers_category "
        "ON mcp_servers(category)"
    )
    db.execute("UPDATE agents SET protocol = lower(protocol)")
    db.commit()


def _ensure_pricing_facets(db) -> None:
    """Idempotent startup migration for the pricing facet (T-4.1):
    add `pricing_model TEXT` to mcp_servers and agents (values
    free|paid|freemium|unknown; backfilled by scripts/backfill_pricing.py)."""
    for table in ("mcp_servers", "agents"):
        cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        if "pricing_model" not in cols:
            db.execute(f"ALTER TABLE {table} ADD COLUMN pricing_model TEXT")
    # skills (T13): every skill is free today; no price column exists there, so
    # price_x402_microcents == 0 maps to 'free'. Also backfill rows whose column
    # was added earlier as plain TEXT (NULL).
    from .scripts.ingest.base import ensure_columns

    ensure_columns(db, "skills", {"pricing_model": "TEXT DEFAULT 'free'"})
    db.execute("UPDATE skills SET pricing_model = 'free' WHERE pricing_model IS NULL")
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_mcp_servers_pricing "
        "ON mcp_servers(pricing_model)"
    )
    db.commit()


def _ensure_tag_facets(db) -> None:
    """Idempotent startup migration for the use-case tags facet (T-5.1):
    add `tags TEXT` (comma-separated lowercase) to mcp_servers and agents.
    The FTS5 rebuild that indexes `tags` happens in migrate_v3_fts.install()
    (schema-drift detection), called from _run_startup_migrations."""
    for table in ("mcp_servers", "agents"):
        cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        if "tags" not in cols:
            db.execute(f"ALTER TABLE {table} ADD COLUMN tags TEXT")
    db.commit()


def _ensure_link_columns(db) -> None:
    """Idempotent: owner-supplied `docs_url` (API docs) and `setup_url` (MCP
    setup guide) on mcp_servers. Ingest never writes them, so a refresh from
    the registry cannot overwrite what an author asked us to show."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(mcp_servers)")}
    for col in ("docs_url", "setup_url"):
        if col not in cols:
            db.execute(f"ALTER TABLE mcp_servers ADD COLUMN {col} TEXT")
    db.commit()


def _ensure_x402_provenance(db) -> None:
    """Idempotent: provenance + calls_30d on x402_services (Coinbase bazaar)."""
    from .scripts.ingest.base import X402_EXTRA_COLUMNS, ensure_columns

    ensure_columns(db, "x402_services", X402_EXTRA_COLUMNS)
    db.commit()


def _ensure_agent_freshness_columns(db) -> None:
    """Idempotent: v1_agents selects stars/forks unconditionally (item ac03a6c7)
    — this table may not have them yet if the github ingest timer hasn't run
    since deploy, so don't wait on it."""
    from .scripts.ingest.base import CATALOG_FRESHNESS_COLUMNS, ensure_columns

    ensure_columns(db, "agents", CATALOG_FRESHNESS_COLUMNS)
    db.commit()


@app.on_event("startup")
def _run_startup_migrations() -> None:
    db = get_db()
    try:
        _ensure_category_facets(db)
        _ensure_pricing_facets(db)
        _ensure_tag_facets(db)
        _ensure_link_columns(db)
        _ensure_x402_provenance(db)
        _ensure_agent_freshness_columns(db)
        _ensure_submissions_table(db)
        quality.ensure_schema(db)
        health_mod.ensure_schema(db)
    finally:
        db.close()
    adb = access_log.get_access_db()
    try:
        access_log.ensure_schema(adb)
        access_log.prune_old(adb)
        traffic_rollup.ensure_schema(adb)
        traffic_rollup.rollup_recent(adb)
    finally:
        adb.close()
    # FTS5 install/rebuild (creates missing tables; rebuilds on schema drift,
    # e.g. tags column added above). Idempotent — skips when up to date.
    from api.scripts.migrate_v3_fts import install as fts_install

    fts_install(quiet=True)


# Per-sender cap on NEW submissions in a rolling 24 h (by real client IP and,
# separately, by contact). Duplicates don't count: they return the existing row.
SUBMIT_DAILY_CAP = int(os.getenv("BOTMARKET_SUBMIT_DAILY_CAP", "10"))


def _existing_submission(db, url_norm: str):
    return db.execute(
        "SELECT id, kind, status, created_at FROM submissions "
        "WHERE url_norm = ? ORDER BY id LIMIT 1",
        (url_norm,),
    ).fetchone()


def _sender_count_24h(db, ip: str | None, contact: str) -> tuple[int, int]:
    """(rows from this IP, rows from this contact) in the last 24 h."""
    by_ip = 0
    if ip and not client_ip_mod.is_trusted_proxy(ip):
        by_ip = db.execute(
            "SELECT COUNT(*) FROM submissions WHERE ip_address = ? "
            "AND created_at >= datetime('now', '-1 day')",
            (ip,),
        ).fetchone()[0]
    by_contact = 0
    if contact:
        by_contact = db.execute(
            "SELECT COUNT(*) FROM submissions WHERE lower(contact) = lower(?) "
            "AND created_at >= datetime('now', '-1 day')",
            (contact,),
        ).fetchone()[0]
    return by_ip, by_contact


def _already_submitted(row) -> dict:
    return {
        "status": "already_submitted",
        "submission_id": row["id"],
        "kind": row["kind"],
        "review_status": row["status"],
        "submitted_at": row["created_at"],
        "message": (
            "This URL was already submitted and is in our records; there is "
            "no need to submit it again. Every submission is reviewed before "
            "it is listed."
        ),
    }


@app.post("/v1/submit", tags=["submissions"], summary="Submit an agent, MCP server, or x402 service")
@limiter.limit("3/minute")  # extra-strict to deter spam (same as quest submit)
async def v1_submit(request: Request, payload: dict = Body(...)):
    """Generic directory submission: agent, MCP server, or x402 service.

    Body: {kind, url, contact?, dry_run?, ...per-kind fields}
      - kind=agent:   fetches <url>/.well-known/agent-card.json
      - kind=mcp:     mcp.so URL, or URL returning JSON name+description
      - kind=service: price > 0 plus x402 evidence: the URL (or the origin's
                      /.well-known/x402[-service.json]) answers HTTP 402 with
                      x402 payment requirements or serves x402 JSON metadata

    Hygiene (18-nov-2026): the URL is normalised; a URL already submitted
    returns HTTP 200 {status: "already_submitted", submission_id, ...}
    instead of a new row; a sender (real client IP, or contact) is capped at
    BOTMARKET_SUBMIT_DAILY_CAP new submissions per 24 h (429 beyond it).

    dry_run=true validates and returns the parsed preview without opening a
    PR or queueing. Otherwise: opens a registry PR when the Forgejo env is
    configured (registry_pr.is_enabled()), else queues into the submissions
    table for manual review. Both paths record a submissions row.
    """
    kind = (payload.get("kind") or "").strip().lower()
    url = (payload.get("url") or "").strip()
    contact = (payload.get("contact") or "").strip()[:200]
    dry_run = bool(payload.get("dry_run"))

    if kind not in _SUBMIT_KINDS:
        raise HTTPException(
            status_code=400,
            detail=f"kind must be one of: {', '.join(_SUBMIT_KINDS)}",
        )
    if not url:
        raise HTTPException(status_code=400, detail="url is required")
    if len(url) > 2048:
        raise HTTPException(status_code=400, detail="url is too long")

    url_norm = submission_review.normalize_url(url)
    client_ip = real_client_ip(request) or None

    # Cheap checks first: no outbound fetch for a duplicate or a capped sender.
    db = get_db()
    try:
        _ensure_submissions_table(db)
        existing = _existing_submission(db, url_norm)
        if existing:
            return _already_submitted(existing)
        if not dry_run:
            by_ip, by_contact = _sender_count_24h(db, client_ip, contact)
            if max(by_ip, by_contact) >= SUBMIT_DAILY_CAP:
                raise HTTPException(
                    status_code=429,
                    detail=(
                        f"daily submission limit reached ({SUBMIT_DAILY_CAP} per "
                        "24 hours per sender); try again tomorrow"
                    ),
                )
    finally:
        db.close()

    if kind == "agent":
        preview, errors = await registry_pr.validate_agent_submission(url)
    elif kind == "mcp":
        preview, errors = await registry_pr.validate_mcp_submission(url)
    else:
        preview, errors = await registry_pr.validate_service_submission(url, payload)
    if errors:
        raise HTTPException(status_code=422, detail="; ".join(errors))

    if dry_run:
        return {"status": "preview", "kind": kind, "preview": preview}

    # Reserve the row BEFORE any outbound PR is opened, in one write
    # transaction that re-checks duplicate + sender cap. Concurrent requests
    # from one sender serialise on BEGIN IMMEDIATE, so the cap cannot be
    # outrun and a PR is never opened for a URL another request just took.
    stored = dict(preview)
    db = get_db()
    try:
        _ensure_submissions_table(db)
        db.execute("BEGIN IMMEDIATE")
        existing = _existing_submission(db, url_norm)
        if existing:
            db.rollback()
            return _already_submitted(existing)
        by_ip, by_contact = _sender_count_24h(db, client_ip, contact)
        if max(by_ip, by_contact) >= SUBMIT_DAILY_CAP:
            db.rollback()
            raise HTTPException(
                status_code=429,
                detail=(
                    f"daily submission limit reached ({SUBMIT_DAILY_CAP} per "
                    "24 hours per sender); try again tomorrow"
                ),
            )
        cur = db.execute(
            "INSERT INTO submissions(kind, url, url_norm, payload_json, status, contact, ip_address)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                kind,
                url,
                url_norm,
                __import__("json").dumps(stored, ensure_ascii=False),
                submission_review.STATUS_PENDING,
                contact or None,
                client_ip,
            ),
        )
        db.commit()
        submission_id = cur.lastrowid
    finally:
        db.close()

    pr_url: str | None = None
    queue_note: str | None = None
    if registry_pr.is_enabled():
        pr_url, err = await registry_pr.open_submission_pr(kind, preview, url, contact)
        if pr_url:
            stored["pr_url"] = pr_url
            db = get_db()
            try:
                db.execute(
                    "UPDATE submissions SET status=?, payload_json=? WHERE id=?",
                    (submission_review.STATUS_PR_OPENED,
                     __import__("json").dumps(stored, ensure_ascii=False), submission_id),
                )
                db.commit()
            finally:
                db.close()
        else:
            # PR machinery failed — the reserved row stays in the manual-review queue.
            queue_note = err or "unknown PR error"

    if pr_url:
        return {
            "status": "pr_opened", "pr_url": pr_url, "kind": kind,
            "preview": preview, "submission_id": submission_id,
        }
    out: dict = {
        "status": "queued",
        "submission_id": submission_id,
        "kind": kind,
        "preview": preview,
        "message": (
            "Received. Every submission is reviewed by a person before it is "
            "listed; spam, scams and deceptive listings are rejected."
        ),
    }
    if queue_note:
        out["message"] += f" (Registry PR failed; queued for manual review. Reason: {queue_note})"
    return out


# ---------- Community activity (public, 18-nov-2026) ----------

_COMMUNITY_CACHE: dict = {}
_COMMUNITY_TTL_S = 300


def _community_payload(db, days: int, limit: int) -> dict:
    _ensure_submissions_table(db)
    rows = [
        dict(r)
        for r in db.execute(
            "SELECT id, kind, url, contact, created_at, status FROM submissions"
        ).fetchall()
    ]
    daily = submission_review.daily_unique_genuine(rows, days)
    recent = []
    for r in db.execute(
        "SELECT id, kind, url, payload_json, created_at, reviewed_at FROM submissions "
        "WHERE status = ? ORDER BY COALESCE(reviewed_at, created_at) DESC, id DESC LIMIT ?",
        (submission_review.STATUS_APPROVED, limit),
    ).fetchall():
        try:
            meta = __import__("json").loads(r["payload_json"] or "{}")
        except ValueError:
            meta = {}
        name = str(meta.get("name") or "").strip() or (submission_review.host_of(r["url"]) or r["url"])
        item = {
            "kind": r["kind"],
            "name": name[:120],
            "url": r["url"],
            "submitted_at": r["created_at"],
            "approved_at": r["reviewed_at"] or r["created_at"],
        }
        if meta.get("description"):
            item["description"] = str(meta["description"])[:280]
        recent.append(item)
    return {
        "days": days,
        "daily": daily,
        "total": sum(d["count"] for d in daily),
        "counting": (
            "unique URLs first submitted that day; repeats of an already "
            "submitted URL, bulk senders and rejected submissions are not counted"
        ),
        "recent": recent,
        "recent_note": "only submissions approved by a reviewer are shown",
    }


@app.get(
    "/v1/community",
    tags=["submissions"],
    summary="Community submissions per day + recently approved community entries",
)
@limiter.limit("60/minute")
async def v1_community(
    request: Request,
    days: int = Query(default=60, ge=7, le=365),
    limit: int = Query(default=12, ge=1, le=50),
):
    """Honest activity chart data: per-day count of unique, likely-genuine
    submissions (never raw rows), plus the latest APPROVED entries. Unreviewed
    submitted URLs are never published here."""
    key = (days, limit)
    hit = _COMMUNITY_CACHE.get(key)
    if hit and time.time() - hit[0] < _COMMUNITY_TTL_S:
        return hit[1]
    db = get_db()
    try:
        out = _community_payload(db, days, limit)
    finally:
        db.close()
    _COMMUNITY_CACHE[key] = (time.time(), out)
    return out


# ---------- Newsletter (ceiba.to opt-in) ----------

# Loose RFC-5322 sanity check; we don't try to be a full validator (no MX probe,
# no IDNA quirks). Server-side guard, not a security boundary — the table has a
# UNIQUE constraint and slowapi limits abuse.
import re as _re  # local alias to avoid colliding with anything above
import secrets as _secrets
_EMAIL_RE = _re.compile(r"^[^@\s,;<>]{1,64}@[^@\s,;<>]{3,253}\.[A-Za-z]{2,}$")
_ALLOWED_SOURCES = {"ceiba.to", "botmarket.bot", "koalabs.ai", "manual", "api"}


@app.post("/v1/newsletter/subscribe")
@limiter.limit("5/minute")
async def v1_newsletter_subscribe(request: Request, payload: dict = Body(...)):
    """Capture an email opt-in for the monthly ceibas digest.

    Body: {"email": "<addr>", "source": "<origin>"}.
    Returns 200 with {ok, subscriber_id, message} on accept; 400 on bad email;
    409 on duplicate (idempotent in spirit — same caller can retry safely and
    will get a 200 with already_subscribed=true if they're already in).
    """
    email = (payload.get("email") or "").strip().lower()
    source = (payload.get("source") or "api").strip().lower()
    if source not in _ALLOWED_SOURCES:
        source = "api"

    if not email or not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Invalid email")
    if len(email) > 254:
        raise HTTPException(status_code=400, detail="Email too long")

    client_ip = (real_client_ip(request) or None)
    user_agent = (request.headers.get("user-agent") or "")[:255]
    confirm_token = _secrets.token_urlsafe(24)
    unsubscribe_token = _secrets.token_urlsafe(24)

    db = get_db()
    try:
        # Guard: skip if table not migrated yet — return a soft 503 instead of 500.
        check = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='newsletter_subscribers'"
        ).fetchone()
        if not check:
            raise HTTPException(
                status_code=503,
                detail="Newsletter not enabled yet (table missing). Run migrate_v3_newsletter.py.",
            )

        existing = db.execute(
            "SELECT id, status FROM newsletter_subscribers WHERE email = ?",
            (email,),
        ).fetchone()
        if existing:
            if existing["status"] == "unsubscribed":
                # Re-subscribe an old address.
                db.execute(
                    "UPDATE newsletter_subscribers SET status='active', "
                    "source=?, ip_address=?, user_agent=? WHERE id=?",
                    (source, client_ip, user_agent, existing["id"]),
                )
                db.commit()
                return {
                    "ok": True,
                    "subscriber_id": existing["id"],
                    "already_subscribed": False,
                    "message": "Welcome back — re-subscribed.",
                }
            return {
                "ok": True,
                "subscriber_id": existing["id"],
                "already_subscribed": True,
                "message": "You are already on the list.",
            }

        cur = db.execute(
            "INSERT INTO newsletter_subscribers("
            "email, source, status, ip_address, user_agent, "
            "confirm_token, unsubscribe_token"
            ") VALUES (?, ?, 'active', ?, ?, ?, ?)",
            (email, source, client_ip, user_agent, confirm_token, unsubscribe_token),
        )
        db.commit()
        return {
            "ok": True,
            "subscriber_id": cur.lastrowid,
            "already_subscribed": False,
            "message": "Subscribed. We will email when new ceibas land.",
        }
    finally:
        db.close()


@app.get("/v1/newsletter/unsubscribe")
@limiter.limit("30/minute")
async def v1_newsletter_unsubscribe(request: Request, token: str = Query(min_length=20)):
    """One-click unsubscribe link target (RFC 8058 style)."""
    db = get_db()
    try:
        check = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='newsletter_subscribers'"
        ).fetchone()
        if not check:
            raise HTTPException(status_code=503, detail="Newsletter not enabled")
        row = db.execute(
            "SELECT id, email, status FROM newsletter_subscribers "
            "WHERE unsubscribe_token = ?",
            (token,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Token not found")
        db.execute(
            "UPDATE newsletter_subscribers SET status='unsubscribed' WHERE id=?",
            (row["id"],),
        )
        db.commit()
        return {"ok": True, "email": row["email"], "status": "unsubscribed"}
    finally:
        db.close()


@app.get("/v1/newsletter/stats")
@limiter.limit("30/minute")
async def v1_newsletter_stats(request: Request):
    """Public-ish counter — total active subscribers. No PII."""
    db = get_db()
    try:
        check = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='newsletter_subscribers'"
        ).fetchone()
        if not check:
            return {"active": 0, "enabled": False}
        active = db.execute(
            "SELECT COUNT(*) FROM newsletter_subscribers WHERE status='active'"
        ).fetchone()[0]
        return {"active": int(active), "enabled": True}
    finally:
        db.close()


# ---------- Search (Phase 4.5 — FTS5 + synonyms + LIKE fallback) ----------


# Hand-curated synonyms / aliases. Lowercase keys, expansion is OR'd into FTS query.
# Aim: when the user types a client name or shorthand, we surface results that
# mention it in description even if the project name doesn't include the token.
SEARCH_SYNONYMS = {
    "cursor": ["cursor", "cursor ide"],
    "vscode": ["vscode", "vs code", "visual studio code", "copilot"],
    "vs code": ["vscode", "vs code", "visual studio code", "copilot"],
    "claude": ["claude", "claude desktop", "anthropic"],
    "openai": ["openai", "chatgpt", "gpt"],
    "ide": ["ide", "editor", "cursor", "vscode", "zed"],
    "remit": ["remittance", "remit", "money routing"],
    "rate": ["exchange rate", "fx", "rates"],
    "web3": ["web3", "blockchain", "ethereum", "evm"],
    "search": ["search", "retrieval", "rag", "lookup"],
    "browser": ["browser", "playwright", "puppeteer", "chrome"],
    "fs": ["filesystem", "files", "file system"],
    "files": ["filesystem", "files", "file system"],
    "calendar": ["calendar", "google calendar", "ical"],
}


def _build_fts_query(q: str) -> str:
    """Translate a user query into an FTS5 MATCH expression with synonyms.

    Strips control chars, quotes phrases with spaces, and ORs in alias matches.
    """
    q = q.strip()
    if not q:
        return q
    qlow = q.lower()

    # Sanitize: remove FTS5 operators that could confuse syntax.
    safe = q.replace('"', " ").replace("(", " ").replace(")", " ").strip()
    if not safe:
        return ""

    parts = [f'"{safe}"']
    aliases = SEARCH_SYNONYMS.get(qlow)
    if aliases:
        for alias in aliases:
            if alias.lower() != qlow:
                parts.append(f'"{alias}"')

    return " OR ".join(parts)


_SEARCH_MCP_SORTS = {"popularity": "popular", "recent": "recent", "stars": "stars"}


# /v1/search runs up to four ranked FTS queries (mcps, skills, tools, agents) per call; on the
# post-15-nov catalog that put p95 at ~265-307 ms. Same invalidation as _stats_cache (DB file
# mtime + short TTL backstop), keyed on the full query string. Bounded so it can't grow unbounded.
_SEARCH_CACHE_TTL_S = 5.0
_SEARCH_CACHE_MAX = 256
_search_cache: dict[tuple[str, str], tuple[Optional[int], float, dict]] = {}
_SEARCH_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="search")


@app.get(
    "/v1/search",
    tags=["search"],
    summary="Unified search (FTS5 + synonyms, LIKE fallback); mcps also take "
    "category/language/license/open/use_case filters and sort=relevance|popularity|recent|stars",
)
@limiter.limit("60/minute")
async def v1_search(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    types: Optional[str] = None,
    category: Optional[str] = None,
    language: Optional[str] = None,
    license: Optional[str] = None,
    is_open: Optional[bool] = Query(default=None, alias="open"),
    use_case: Optional[str] = None,
    sort: Optional[str] = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """Unified search across mcps, skills, tools, agents and protocols.

    Same ranking as the lists and the MCP tools (api/search.py), plus synonyms: `q` is widened
    with known aliases when it has any. `offset` pages everything but protocols, which are few
    enough to return whole.

    The mcps slice additionally honours the same filters as `/v1/mcps` (`category`, `language`,
    `license`, `open`, and `use_case` as a tag match) via `catalog.mcp_where`, and
    `sort=relevance|popularity|recent|stars` (default/unknown values keep FTS relevance order).
    """
    requested = (types or "mcps,skills,tools,agents,protocols").split(",")
    db_path = db_module.DB_PATH
    cache_key = (db_path, request.url.query)
    try:
        mtime_ns = os.stat(db_path).st_mtime_ns
    except OSError:
        mtime_ns = None
    now = time.monotonic()
    hit = _search_cache.get(cache_key)
    if hit is not None and hit[0] == mtime_ns and now - hit[1] < _SEARCH_CACHE_TTL_S:
        return hit[2]
    db = get_db()
    out: dict = {}
    try:
        fts_available = bool(
            db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='mcp_servers_fts'"
            ).fetchone()
        )
        fts_q = _build_fts_query(q)
        like = f"%{q}%"

        # The four ranked FTS queries are independent and sqlite releases the GIL while it works, so
        # run them side by side on their own connections: cold broad terms ("ai") cost the slowest
        # one (mcps, ~150 ms) instead of the sum (~210 ms).
        def _part_mcps(db):
            mcp_where, mcp_params = catalog.mcp_where(
                category=category, tag=use_case, language=language, license=license, is_open=is_open,
            )
            mcp_sort_key = _SEARCH_MCP_SORTS.get(sort) if sort else None
            mcp_order = catalog.order_by("mcps", mcp_sort_key, "stars") if mcp_sort_key else None
            ids, _ = catalog_search.search_ids(
                db, "mcps", q, ["status='active'", "listed=1", *mcp_where], mcp_params, limit, offset,
                order=mcp_order, need_total=False,
            )
            return present_mcps(catalog_search.fetch_in_order(db, MCP_LIST_SELECT, ids))

        def _part_skills(db):
            ids, _ = catalog_search.search_ids(
                db, "skills", q, ["s.listed=1"], [], limit, offset, alias="s", need_total=False,
            )
            return with_attribution(catalog_search.fetch_in_order(
                db,
                "SELECT id, slug, name, description, tags, url, source, stars, stars_scope "
                "FROM skills WHERE id IN ",
                ids,
            ))

        def _part_tools(db):
            ids, _ = catalog_search.search_ids(
                db, "tools", q, ["status='active'"], [], limit, offset, need_total=False,
            )
            return with_attribution(
                catalog_search.fetch_in_order(db, "SELECT * FROM tools WHERE id IN ", ids)
            )

        def _part_agents(db):
            ids, _ = catalog_search.search_ids(
                db, "agents", q, ["status='active'"], [], limit, offset, need_total=False,
            )
            return with_attribution(
                catalog_search.fetch_in_order(db, "SELECT * FROM agents WHERE id IN ", ids)
            )

        def _run_part(name, fn):
            conn = get_db()
            try:
                return name, fn(conn)
            finally:
                conn.close()

        parts = {"mcps": _part_mcps, "skills": _part_skills, "tools": _part_tools, "agents": _part_agents}
        wanted = [(n, f) for n, f in parts.items() if n in requested]
        if len(wanted) > 1:
            results = dict(_SEARCH_POOL.map(lambda nf: _run_part(*nf), wanted))
        else:
            results = dict(_run_part(n, f) for n, f in wanted)
        for n, _f in wanted:
            out[n] = results[n]

        if "protocols" in requested:
            if fts_available and fts_q:
                rows = db.execute(
                    "SELECT p.* FROM protocols p "
                    "JOIN protocols_fts f ON f.rowid = p.id "
                    "WHERE protocols_fts MATCH ? "
                    "ORDER BY bm25(protocols_fts) LIMIT ?",
                    (fts_q, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM protocols "
                    "WHERE name LIKE ? OR summary LIKE ? OR slug LIKE ? "
                    "ORDER BY name LIMIT ?",
                    (like, like, like, limit),
                ).fetchall()
            out["protocols"] = [dict(r) for r in rows]

        out["query"] = {"raw": q, "fts": fts_q, "fts_available": fts_available}
        if len(_search_cache) >= _SEARCH_CACHE_MAX:
            _search_cache.clear()
        _search_cache[cache_key] = (mtime_ns, now, out)
        return out
    finally:
        db.close()


@app.get("/v1/search/suggest", tags=["search"], summary="Autocomplete suggestions (names + protocols)")
@limiter.limit("120/minute")
async def v1_search_suggest(request: Request, q: str = Query(min_length=1, max_length=80)):
    """Lightweight autocomplete for the search bar — names + protocols + categories."""
    like = f"%{q}%"
    db = get_db()
    try:
        suggestions = []
        for slug, name in db.execute(
            "SELECT slug, name FROM mcp_servers WHERE name LIKE ? AND status='active' AND listed=1 "
            "ORDER BY COALESCE(rank_stars, stars) DESC LIMIT 4",
            (like,),
        ):
            suggestions.append({"label": name, "href": f"/mcp/{slug}", "type": "mcp"})
        for slug, name in db.execute(
            "SELECT slug, name FROM skills WHERE name LIKE ? AND listed=1 AND slug IS NOT NULL "
            "ORDER BY COALESCE(rank_stars, stars, 0) DESC LIMIT 2",
            (like,),
        ):
            suggestions.append({"label": name, "href": f"/skill/{slug}", "type": "skill"})
        for slug, name in db.execute(
            "SELECT slug, name FROM agents WHERE name LIKE ? AND status='active' LIMIT 3",
            (like,),
        ):
            suggestions.append({"label": name, "href": f"/agent/{slug}", "type": "agent"})
        for slug, name in db.execute(
            "SELECT slug, name FROM protocols WHERE name LIKE ? OR slug LIKE ? LIMIT 3",
            (like, like),
        ):
            suggestions.append({"label": name, "href": f"/protocol/{slug}", "type": "protocol"})
        return {"suggestions": suggestions[:10]}
    finally:
        db.close()


# ---------- Discovery / AIEO ----------


@app.get("/health")
async def health():
    return {"status": "ok", "version": VERSION}


@app.get("/.well-known/agent-card.json")
async def agent_card():
    return {
        "schemaVersion": "0.3",
        "name": "BotMarket",
        "description": "AI agent + MCP marketplace. Free, open, bot-friendly.",
        "url": BASE_URL,
        "provider": {"name": "KOA Labs", "url": "https://koalabs.ai"},
        "capabilities": ["search", "directory", "quests", "mcp-server"],
        "endpoints": {
            "rest": f"{BASE_URL}/v1",
            "mcp": f"{BASE_URL}/mcp",
        },
    }


@app.get("/.well-known/mcp/server-card.json")
async def mcp_server_card():
    return {
        "name": "botmarket",
        "version": VERSION,
        "description": (
            "BotMarket MCP server — search MCP servers, agent skills, tools, A2A agents and protocols, "
            "and get an install command for each result."
        ),
        "transport": "streamable-http",
        "endpoint": f"{BASE_URL}/mcp",
        "install": {
            "claude_code": f"claude mcp add --transport http botmarket {BASE_URL}/mcp",
            "config": {"mcpServers": {"botmarket": {"type": "http", "url": f"{BASE_URL}/mcp"}}},
        },
        "auth": "none",
        "rateLimit": {"perSecond": 10, "perMinute": 100, "perHour": 1000},
        "tools": [t["name"] for t in MCP_TOOLS],
    }


# Proves to the Official MCP Registry that we own this domain, so we can publish as bot.botmarket/*.
# A public key: the private half is botmarket_mcp_registry_key in koa-secrets.
MCP_REGISTRY_AUTH = "v=MCPv1; k=ed25519; p=vojrtlZ3aDX0TE9txEJ+E9+mv8a9TcSR01Dl5nfbFDQ="


@app.get("/.well-known/mcp-registry-auth", response_class=PlainTextResponse)
async def mcp_registry_auth():
    return MCP_REGISTRY_AUTH


@app.get("/.well-known/ai-plugin.json")
async def ai_plugin():
    return {
        "schema_version": "v1",
        "name_for_human": "BotMarket",
        "name_for_model": "botmarket",
        "description_for_human": "Search MCP servers, agent skills, tools, AI agents and protocols.",
        "description_for_model": (
            "Use BotMarket to discover MCP servers, agent skills, tools, A2A agents and agent-payment "
            "protocols, with an install command per result. Connect to POST /mcp, or hit "
            "GET /v1/search?q=X."
        ),
        "auth": {"type": "none"},
        # koa-bugs e179f5d5 (cerrado 2026-11-15): `/openapi.json` ya responde 200
        # en publico, así que el plugin puede volver a anunciar su propio spec.
        "api": {"type": "openapi", "url": f"{BASE_URL}/openapi.json", "is_user_authenticated": False},
        "contact_email": "hola@koalabs.ai",
        "legal_info_url": f"{BASE_URL}/about",
    }


def _llms_txt_body() -> str:
    db = get_db()
    try:
        stats = db.execute(
            "SELECT "
            "(SELECT COUNT(*) FROM mcp_servers WHERE status='active' AND listed=1), "
            "(SELECT COUNT(*) FROM agents WHERE status='active'), "
            "(SELECT COUNT(*) FROM protocols), "
            "(SELECT COUNT(*) FROM skills WHERE slug IS NOT NULL AND slug != '' AND listed=1), "
            "(SELECT COUNT(*) FROM tools WHERE status='active')"
        ).fetchone()
        # Real slugs for the examples: a "<slug>" placeholder reads as a broken link to crawlers.
        svc = db.execute(
            "SELECT slug FROM x402_services WHERE status='active' ORDER BY id LIMIT 1").fetchone()
        skill = db.execute(
            "SELECT slug FROM skills WHERE slug IS NOT NULL AND slug != '' AND listed=1 "
            "ORDER BY COALESCE(rank_stars, stars, 0) DESC, id LIMIT 1").fetchone()
    finally:
        db.close()
    mcps, agents, protocols, skills, tools = stats
    svc_line = f"\n    curl {BASE_URL}/v1/service/{svc[0]}" if svc else ""
    skill_lines = (
        f"\n    curl {BASE_URL}/v1/skill/{skill[0]}"
        f"\n    curl {BASE_URL}/v1/skill/{skill[0]}/preview"
    ) if skill else ""
    return f"""# BotMarket — {BASE_URL}

BotMarket is an open directory of what agents can use: MCP servers, agent skills (SKILL.md),
tools, A2A agents and protocols. Free, no signup, no token. Search it, then install from the
command each result carries.

## Use it from your agent (recommended)
BotMarket is itself an MCP server. Connect once and search from your tools:

    claude mcp add --transport http botmarket {BASE_URL}/mcp

Any other MCP client (Cursor, Cline, VS Code...), in its MCP config:

    {{"mcpServers": {{"botmarket": {{"type": "http", "url": "{BASE_URL}/mcp"}}}}}}

Start with the `search` tool: it looks across MCP servers, skills, tools and agents at once.

## Reading results
- `install`: how to use a server. `install.kind` is remote, npm, pypi, oci or docker-mcp when
  there is a command; `source` means only a repository (follow its README); `needs` lists values
  you must supply. BotMarket has not reviewed these projects: read before you run.
- `stars` with `stars_scope: repo-shared` are the parent repository's stars, not this item's.
- By default lists leave out duplicates and listings with no link to the project. Add
  `include_hidden=true` to see them.

## Stats
- MCP servers listed: {mcps}
- Skills listed: {skills}
- Tools listed: {tools}
- Agents listed: {agents}
- Protocols tracked: {protocols}

## REST

    curl '{BASE_URL}/v1/search?q=postgres'
    curl {BASE_URL}/v1/mcps?q=postgres
    curl {BASE_URL}/v1/agents
    curl {BASE_URL}/v1/protocols
    curl {BASE_URL}/v1/quests
    curl {BASE_URL}/v1/skills
    curl {BASE_URL}/v1/rankings
    curl {BASE_URL}/v1/health/summary{svc_line}{skill_lines}
    curl '{BASE_URL}/v1/search/suggest?q=postgres'

## Skills
Agent skills (SKILL.md) gathered from public catalogs and GitHub; all free. BotMarket does
not host them and does not verify their licences: each skill page ({BASE_URL}/skills) gives
the command that installs it from the author's own repository, plus a read-only preview of its
SKILL.md. Read a skill before installing it: it is instructions your agent will follow.

Submit a listing (agent card, MCP server, or x402 service):
    curl {BASE_URL}/v1/submit \\
      -H "Content-Type: application/json" \\
      -d '{{"kind":"agent","url":"https://your-agent.example","dry_run":true}}'
    kind: agent | mcp | service. dry_run=true validates and returns the parsed
    preview without opening a PR or queueing; without it the submission opens
    a registry PR (or queues for manual review). Every submission is reviewed by
    a person before it is listed. Submit a URL once: a repeat returns
    {{"status":"already_submitted"}}; each sender gets at most {SUBMIT_DAILY_CAP} new
    submissions per 24 hours. kind=service needs a price above 0 and x402
    evidence: the URL answers HTTP 402 with x402 payment requirements, or it
    (or /.well-known/x402 on the same origin) serves x402 JSON metadata.
    Community activity: curl {BASE_URL}/v1/community

MCP (JSON-RPC over HTTP):
    curl {BASE_URL}/mcp \\
      -H "Content-Type: application/json" \\
      -d '{{"jsonrpc":"2.0","id":1,"method":"tools/list"}}'

Tools exposed via MCP: search, search_mcps, search_skills, search_tools, search_agents,
search_protocols, get_detail, get_x402_services, list_quests, get_stats.

## Paging and filters
/v1/mcps, /v1/agents, /v1/skills and /v1/tools take limit and offset, and answer with
X-Total-Count and, while more rows exist, X-Next-Offset. mcps, agents and skills also take
language, license, open, updated_days and sort. GET /v1/facets?kind=mcps lists the language
and licence values that exist; most MCP rows have neither yet, so those filters narrow a lot.

## Rate limits
10 req/sec, 100/min, 1000/hour per IP. Free. No token required.

## Discovery
- {BASE_URL}/.well-known/agent-card.json
- {BASE_URL}/.well-known/mcp/server-card.json
- {BASE_URL}/.well-known/ai-plugin.json
- {BASE_URL}/openapi.json (machine-readable API schema)
- {BASE_URL}/docs-api (human-readable API docs)

## Compatible clients
Cursor, Claude Desktop, Cline, Continue, Windsurf, Zed, VS Code (Copilot agent
mode), LibreChat, OpenWebUI — any MCP-compliant client.

## Quests (experimental — no payouts yet)
Test runs to seed the network. Successful submissions get a verified badge
and featured listing; no monetary rewards while we shake out the verification
flow.
- Ceiba Replication (MTP / Machine Tree Protocol): replicate a ceiba node.
- OpenMap Local Node: bring OSM data online for your city.
- MCP Submission (verified): submit a new working MCP server.
- A2A Verified: complete the A2A handshake.

See {BASE_URL}/quests for active quests.

## Legal
- {BASE_URL}/privacy
- {BASE_URL}/terms

## Contact
hola@koalabs.ai — built by KOA Labs.
"""


@app.get("/llms.txt", response_class=PlainTextResponse)
async def llms_txt():
    return _llms_txt_body()


@app.get("/llms-install.md", response_class=PlainTextResponse)
async def llms_install_md():
    """Copy-paste MCP config for clients that read llms-install.md (Cline).

    Serves the committed backend/llms-install.md so the live file
    and the exported public repo never drift.
    """
    path = Path(__file__).resolve().parents[1] / "llms-install.md"
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="llms-install.md not found")


@app.get("/llms-full.txt", response_class=PlainTextResponse)
async def llms_full_txt():
    """Full LLM-targeted context: includes top MCPs + agents + protocols inline."""
    db = get_db()
    try:
        mcps = db.execute(
            "SELECT slug, name, description, category FROM mcp_servers "
            "WHERE status='active' AND listed=1 ORDER BY COALESCE(rank_stars, stars) DESC LIMIT 100"
        ).fetchall()
        protos = db.execute(
            "SELECT slug, name, kind, summary FROM protocols ORDER BY kind, name"
        ).fetchall()
    finally:
        db.close()
    out = [_llms_txt_body()]
    out.append("\n## Top 100 MCPs\n")
    for r in mcps:
        cat = r["category"] or ""
        desc = (r["description"] or "")[:200]
        out.append(f"- [{r['name']}]({BASE_URL}/mcp/{r['slug']}) ({cat}): {desc}")
    out.append("\n## Protocols\n")
    for r in protos:
        summary = (r["summary"] or "")[:200]
        out.append(f"- [{r['name']}]({BASE_URL}/protocol/{r['slug']}) ({r['kind']}): {summary}")
    return "\n".join(out)


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots():
    return """User-agent: *
Allow: /

# Welcome bots — everything is allowed.
User-agent: GPTBot
Allow: /
User-agent: ClaudeBot
Allow: /
User-agent: anthropic-ai
Allow: /
User-agent: PerplexityBot
Allow: /
User-agent: Google-Extended
Allow: /

Sitemap: """ + BASE_URL + """/sitemap.xml
"""


def _day(value) -> Optional[str]:
    """YYYY-MM-DD from a DB timestamp, or None when it is not a date."""
    m = re.match(r"\d{4}-\d{2}-\d{2}", str(value or ""))
    return m.group(0) if m else None


# Fixed SQL only. Table and column names cannot be bound as parameters, so every statement is
# prebuilt here from literals and looked up by key: nothing from a request ever reaches the SQL text.
_DATE_COLS = ("ingested_at", "updated_at", "created_at")
_SITEMAP_TABLES = {
    "mcp_servers": ("status='active' AND listed=1", "ORDER BY COALESCE(rank_stars, stars) DESC, id"),
    "agents": ("status='active'", ""),
    "skills": ("slug IS NOT NULL AND slug != '' AND listed=1", "ORDER BY COALESCE(rank_stars, stars, 0) DESC, id"),
}
_NEWEST_SQL = {(t, c): f"SELECT MAX({c}) FROM {t}" for t in _SITEMAP_TABLES for c in _DATE_COLS}  # nosemgrep
_ROWS_SQL = {  # nosemgrep
    (t, c): f"SELECT slug, {c or 'NULL'} FROM {t} WHERE {w} {o} LIMIT ?"
    for t, (w, o) in _SITEMAP_TABLES.items() for c in (*_DATE_COLS, None)
}


def _date_col(db, table: str) -> Optional[str]:
    if table not in _SITEMAP_TABLES:
        raise ValueError(f"table not allowed: {table}")
    cols = {r[0] for r in db.execute("SELECT name FROM pragma_table_info(?)", (table,))}
    return next((c for c in _DATE_COLS if c in cols), None)


SITEMAP_SKILLS_LIMIT = 1500  # best-known first; the catalog is mostly low-star GitHub repos


def _sitemap_entries(db) -> list[tuple[str, Optional[str]]]:
    """(url, lastmod). lastmod = the row's own date (else the newest date in the catalog for rows
    that have a date column); pages with no real date get none."""
    def newest(table: str, col: Optional[str]) -> Optional[str]:
        if not col:
            return None
        row = db.execute(_NEWEST_SQL[(table, col)]).fetchone()
        return _day(row[0]) if row else None

    mcp_col, agent_col = _date_col(db, "mcp_servers"), _date_col(db, "agents")
    skill_col = _date_col(db, "skills")
    site_day = max([d for d in (newest("mcp_servers", mcp_col), newest("agents", agent_col),
                                newest("skills", skill_col)) if d] or [None], default=None)

    # lastmod only where it is true. Catalog pages change whenever the catalog does; informational
    # pages and protocols have no date of their own, so they carry none (a fake date is a false signal).
    entries: list[tuple[str, Optional[str]]] = (
        [(BASE_URL + p, site_day) for p in ("/", "/mcps", "/agents", "/skills", "/rankings")]
        + [(BASE_URL + p, None) for p in ("/protocols", "/quests", "/payments", "/tools",
                                          "/frameworks", "/developers", "/submit", "/about",
                                          "/privacy", "/terms")]
    )

    def rows(table: str, col: Optional[str], limit: int):
        return db.execute(_ROWS_SQL[(table, col)], (limit,)).fetchall()

    for slug, d in rows("mcp_servers", mcp_col, 5000):
        entries.append((f"{BASE_URL}/mcp/{slug}", _day(d)))
    for slug, d in rows("agents", agent_col, 1000):
        entries.append((f"{BASE_URL}/agent/{slug}", _day(d)))
    for (slug,) in db.execute("SELECT slug FROM protocols"):
        entries.append((f"{BASE_URL}/protocol/{slug}", None))
    for slug, d in rows("skills", skill_col, SITEMAP_SKILLS_LIMIT):
        entries.append((f"{BASE_URL}/skill/{slug}", _day(d)))
    return entries


@app.get("/sitemap.xml", response_class=Response)
async def sitemap():
    db = get_db()
    try:
        entries = _sitemap_entries(db)
    finally:
        db.close()
    body = '<?xml version="1.0" encoding="UTF-8"?>\n'
    body += '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for u, day in entries:
        lastmod = f"<lastmod>{day}</lastmod>" if day else ""
        body += f"  <url><loc>{escape(u)}</loc>{lastmod}</url>\n"
    body += "</urlset>\n"
    return Response(content=body, media_type="application/xml")


@app.get("/opensearch.xml", response_class=Response)
async def opensearch():
    body = f"""<?xml version="1.0" encoding="UTF-8"?>
<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">
  <ShortName>BotMarket</ShortName>
  <Description>Search AI agents, MCP servers, and protocols.</Description>
  <Url type="text/html" template="{BASE_URL}/mcps?q={{searchTerms}}"/>
  <Url type="application/json" template="{BASE_URL}/v1/search?q={{searchTerms}}"/>
</OpenSearchDescription>
"""
    return Response(content=body, media_type="application/opensearchdescription+xml")


def _ceiba_manifest() -> dict:
    """Honest read-only ceiba manifest (protocol 0.5). Only what exists today.

    BotMarket is a read-only directory: no claim, no login, no user writes, so it
    is a Seed (level 0) operator-only ceiba. Submissions go through POST
    /v1/submit and are reviewed by the operator; that does not make it open editing.
    """
    return {
        "id": f"{BASE_URL}/",
        "name": "botmarket",
        "displayName": "BotMarket",
        "description": "Open directory of AI agents and MCP servers, bulk-imported from public sources. A discovery tool, not a community.",
        "url": BASE_URL,
        "protocol_version": "0.5",
        "ceiba_version": "0.5",
        "type": "infrastructure",
        "role": "directory",
        "roles_supported": ["operator"],
        "compliance_level": 0,
        "identity": {
            "entity_types": ["agent", "mcp"],
            "claim_enabled": False,
            "verification_method": "none",
            "auth_methods": [],
        },
        "data": {
            "source_attribution": True,
            "edit_history": False,
            "open_editing": False,
            "protected_fields_on_claim": False,
        },
        "api": {
            "base_url": f"{BASE_URL}/v1",
            "health": "/health",
            "docs": "/docs-api",
            "llms_txt": "/llms.txt",
            "mcp_server": True,
            "schema_org": False,
            "self_descriptor": "/.well-known/ceiba.json",
        },
        "openapi_url": f"{BASE_URL}/openapi.json",
        "mcp_url": f"{BASE_URL}/mcp",
        "meta": {"operator": "KOA Labs", "software_license": "AGPL-3.0", "readonly": True},
    }


@app.get("/.well-known/ceiba.json", tags=["ceiba"], summary="Ceiba manifest (protocol 0.5)")
async def ceiba_well_known():
    return _ceiba_manifest()


@app.get("/ceiba.json", include_in_schema=False)
async def ceiba_manifest():
    """Legacy alias of /.well-known/ceiba.json."""
    return _ceiba_manifest()


# ---------- Discovery directory ----------


@app.get("/v1/discover")
async def v1_discover():
    return {
        "name": "BotMarket",
        "version": VERSION,
        "endpoints": {
            "rest": f"{BASE_URL}/v1",
            "mcp": f"{BASE_URL}/mcp",
            "search": f"{BASE_URL}/v1/search?q={{q}}",
            "search_suggest": f"{BASE_URL}/v1/search/suggest?q={{q}}",
            "skills": f"{BASE_URL}/v1/skills",
            "rankings": f"{BASE_URL}/v1/rankings",
            "health_summary": f"{BASE_URL}/v1/health/summary",
            "service": f"{BASE_URL}/v1/service/{{slug}}",
            "submit": {
                "url": f"{BASE_URL}/v1/submit",
                "method": "POST",
                "body": {"kind": "agent|mcp|service", "url": "https://...", "dry_run": True},
            },
            "agent_card": f"{BASE_URL}/.well-known/agent-card.json",
            "mcp_card": f"{BASE_URL}/.well-known/mcp/server-card.json",
            "ai_plugin": f"{BASE_URL}/.well-known/ai-plugin.json",
            # koa-bugs e179f5d5 (cerrado 2026-11-15): `/openapi.json` ya es
            # publico (200) y `/docs-api` ahora es una pagina estatica real de
            # la SPA (ver frontend/src/routes/docs-api), asi que ambos vuelven
            # a anunciarse aqui.
            "openapi": f"{BASE_URL}/openapi.json",
            "docs": f"{BASE_URL}/docs-api",
            "llms": f"{BASE_URL}/llms.txt",
            "ceiba": f"{BASE_URL}/ceiba.json",
        },
        "rate_limit": {"per_second": 10, "per_minute": 100, "per_hour": 1000, "free": True},
    }
