"""Shared browse logic for the catalog lists: filters, sort, pagination, facets.

Used by the REST list endpoints (main.py) and the MCP search tools (mcp_server.py),
so a filter means the same thing on both surfaces.

Only about 3 % of MCP rows have a language or licence (more for agents and skills).
A filter on those columns therefore narrows to the rows where the value is known;
callers should read /v1/facets to offer only values that exist.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

# Every ORDER BY ends on a unique column: offset pagination needs a total order,
# or a row can repeat or vanish between pages. These strings are the only sort SQL
# that exists; a caller's value is only ever a key into this table.
_RECENT = "{p}pushed_at IS NULL, {p}pushed_at DESC, {p}name, {p}id"
SORTS: dict[str, dict[str, str]] = {
    "mcps": {
        # rank_stars: parent-repo stars divided among that repo's rows (api/quality.py).
        # name/id are qualified with the "t." alias search_ids() and the browse queries both
        # use for mcp_servers — bare `name` is ambiguous once mcp_servers_fts joins in (it
        # indexes a name column too).
        "popular": "COALESCE(rank_stars, stars) DESC, COALESCE(downloads_weekly, 0) DESC, t.name, t.id",
        "stars": "COALESCE(rank_stars, stars) DESC, t.name, t.id",
        "recent": _RECENT.format(p="t."),
        "name": "t.name, t.id",
    },
    "agents": {
        # "Agents you can call" (protocol='a2a') default: up first, then featured.
        "featured": "t.health_ok DESC, t.is_featured DESC, t.name, t.id",
        "recent": _RECENT.format(p="t."),
        "name": "t.name, t.id",
    },
    "skills": {
        "popular": "COALESCE(s.rank_stars, s.stars, 0) DESC, s.name, s.id",
        "stars": "COALESCE(s.rank_stars, s.stars, 0) DESC, s.name, s.id",
        "recent": _RECENT.format(p="s."),
        "name": "s.name, s.id",
        "agent": "a.name IS NULL, a.name, s.name, s.id",
    },
    "tools": {
        "name": "name, id",
        "newest": "created_at DESC, name, id",
    },
}

FACET_TABLES = {"mcps": "mcp_servers", "agents": "agents", "skills": "skills"}

# FastAPI `pattern=` values, one per entity, so a bad sort is a 422 and not a silent default.
SORT_PATTERNS = {kind: "^(" + "|".join(sorts) + ")$" for kind, sorts in SORTS.items()}


def order_by(kind: str, sort: Optional[str], default: str) -> str:
    """The ORDER BY for an allowlisted sort name. Unknown names fall back to `default`."""
    sorts = SORTS[kind]
    return sorts.get(sort or default, sorts[default])


def add_filters(
    where: list[str],
    params: list[Any],
    *,
    language: Optional[str] = None,
    license: Optional[str] = None,
    is_open: Optional[bool] = None,
    updated_days: Optional[int] = None,
    prefix: str = "",
) -> None:
    """Append the shared browse filters. `prefix` is a fixed table alias ("s."), never input."""
    if language:
        where.append(f"{prefix}language = ? COLLATE NOCASE")
        params.append(language)
    if license:
        where.append(f"{prefix}license = ? COLLATE NOCASE")
        params.append(license)
    if is_open is not None:
        where.append(f"{prefix}is_open = ?")
        params.append(1 if is_open else 0)
    if updated_days:
        cutoff = datetime.now(timezone.utc) - timedelta(days=updated_days)
        where.append(f"{prefix}pushed_at >= ?")
        # pushed_at holds GitHub's `2026-10-09T12:00:00Z`; compare in the same text format.
        params.append(cutoff.strftime("%Y-%m-%dT%H:%M:%SZ"))


def mcp_where(
    *,
    category: Optional[str] = None,
    pricing: Optional[str] = None,
    tag: Optional[str] = None,
    language: Optional[str] = None,
    license: Optional[str] = None,
    is_open: Optional[bool] = None,
    updated_days: Optional[int] = None,
) -> tuple[list[str], list[Any]]:
    """mcp_servers filter clauses shared by /v1/mcps and the mcps slice of /v1/search:
    category, pricing_model, tag (exact match inside the comma-separated list), plus
    the generic add_filters() set — so a filter means the same thing on both callers.

    category/tag are qualified with the "t." alias every caller's mcp_servers scan uses
    (mcp_servers_fts also indexes a category and a tags column, so bare refs turn
    ambiguous once a caller joins the FTS table in for a `q` search).
    """
    where: list[str] = []
    params: list[Any] = []
    if category:
        where.append("t.category = ?")
        params.append(category)
    if pricing:
        where.append("pricing_model = ?")
        params.append(pricing)
    if tag:
        # Exact tag match inside the comma-separated list (wrapped in commas) — avoids
        # substring FPs like 'base' matching 'database'.
        where.append("',' || COALESCE(t.tags, '') || ',' LIKE ?")
        params.append(f"%,{tag.strip().lower()},%")
    add_filters(where, params, language=language, license=license, is_open=is_open, updated_days=updated_days)
    return where, params


def set_page_headers(response: Any, total: int, offset: int, returned: int) -> None:
    """X-Total-Count always; X-Next-Offset only while there are more rows to fetch."""
    response.headers["X-Total-Count"] = str(total)
    next_offset = offset + returned
    if returned and next_offset < total:
        response.headers["X-Next-Offset"] = str(next_offset)


def facets(db: Any, kind: str, limit: int = 12, protocol: str | None = None) -> dict[str, Any]:
    """Language and licence values that exist for `kind`, with counts, biggest first.

    For agents, `protocol` ('a2a' callable / 'web' projects) scopes every count to
    that /agents view, and `categories` is added so the chips match the list."""
    table = FACET_TABLES[kind]
    active = {"skills": "listed=1", "mcps": "status='active' AND listed=1"}.get(kind, "status='active'")
    params: tuple = ()
    if kind == "agents" and protocol:
        active += " AND protocol = ?"
        params = (protocol,)
    out: dict[str, Any] = {}
    for key, col in (("languages", "language"), ("licenses", "license")):
        rows = db.execute(
            # Same collation as the filter, so Python and python are one option.
            f"SELECT MIN({col}) AS value, COUNT(*) AS count FROM {table} "
            f"WHERE {active} AND {col} IS NOT NULL AND {col} != '' "
            f"GROUP BY {col} COLLATE NOCASE ORDER BY count DESC, value LIMIT ?",
            (*params, limit),
        ).fetchall()
        out[key] = [{"value": r["value"], "count": r["count"]} for r in rows]
    if kind == "agents":
        rows = db.execute(
            f"SELECT category AS value, COUNT(*) AS count FROM agents WHERE {active} "
            "AND category IS NOT NULL AND category != '' "
            "GROUP BY category ORDER BY count DESC, value LIMIT ?",
            (*params, limit),
        ).fetchall()
        out["categories"] = [{"value": r["value"], "count": r["count"]} for r in rows]
    if kind == "skills":
        # Only agents that own skills: most skills come from public catalogs, not an agent.
        rows = db.execute(
            "SELECT a.slug AS value, a.name AS name, COUNT(*) AS count "
            "FROM skills s JOIN agents a ON a.id = s.agent_id "
            "GROUP BY a.slug ORDER BY count DESC, value LIMIT ?",
            (limit,),
        ).fetchall()
        out["agents"] = [{"value": r["value"], "name": r["name"], "count": r["count"]} for r in rows]
    return out
