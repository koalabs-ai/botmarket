"""Catalog search shared by REST and MCP, so a query answers the same on both.

Results used to come from `LIKE '%q%'` sorted by stars, which is why `postgres` returned a TikTok
downloader second (its description mentions Postgres, and it has 21k stars) and `tts` matched
"settings". Now a word match on the search index decides what matches, and what the match hit
decides the order: the server's own name first, stars only inside each tier.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any, Optional

from .quality import name_key

# kind -> (table, fts table, popularity expression)
KINDS: dict[str, tuple[str, str, str]] = {
    "mcps": ("mcp_servers", "mcp_servers_fts", "COALESCE({a}.rank_stars, {a}.stars, 0)"),
    "skills": ("skills", "skills_fts", "COALESCE({a}.rank_stars, {a}.stars, 0)"),
    "agents": ("agents", "agents_fts", "{a}.is_featured"),
    "tools": ("tools", "tools_fts", "NULL"),
}
_HAS_NAME_KEY = {"mcps", "skills"}


def _tokens(q: str) -> list[str]:
    return re.findall(r"[^\W_]+", q.lower())


def fts_expression(q: str, mode: str = "AND") -> Optional[str]:
    """FTS5 query: every word (as a prefix, so postgres finds postgresql). None if no words."""
    tokens = _tokens(q)
    if not tokens:
        return None
    # Tokens hold only letters and digits, so nothing here can be read as an FTS5 operator.
    return f" {mode} ".join(f'"{t}"*' for t in tokens)


def _fts_available(db: Any, fts: str) -> bool:
    row = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (fts,)).fetchone()
    if not row:
        return False
    try:
        return db.execute(f"SELECT COUNT(*) FROM (SELECT 1 FROM {fts} LIMIT 1)").fetchone()[0] > 0
    except sqlite3.Error:
        return False


def _like_clause(kind: str, q: str, a: str) -> tuple[str, list[Any]]:
    cols = ["name", "description"] + (["tags"] if kind in ("mcps", "skills", "agents") else [])
    like = f"%{q}%"
    return "(" + " OR ".join(f"{a}.{c} LIKE ?" for c in cols) + ")", [like] * len(cols)


def _match(db: Any, kind: str, q: str, alias: str, source: str, mode: str) -> tuple[str, str, list[Any]]:
    """(FROM, WHERE fragment, params) for the rows that match.

    Joins from the search index first (CROSS JOIN fixes that order): left alone, SQLite walks the
    listed-rows index and probes each row against the match, which took 700 ms for `memory`.
    """
    _, fts, _ = KINDS[kind]
    expr = fts_expression(q, mode)
    if expr and _fts_available(db, fts):
        return (
            f"{fts} CROSS JOIN {source}",
            f"{fts} MATCH ? AND {alias}.id = {fts}.rowid",
            [expr],
        )
    clause, params = _like_clause(kind, q, alias)
    return source, clause, params


def order_clause(kind: str, q: str, alias: str) -> tuple[str, list[Any]]:
    """ORDER BY by relevance: exact name, a word of the name, inside the name, anywhere else."""
    _, _, pop = KINDS[kind]
    low = q.strip().lower()
    key = name_key(q) or low
    a = alias
    names = f"COALESCE({a}.name_key, lower({a}.name))" if kind in _HAS_NAME_KEY else f"lower({a}.name)"
    # With equal popularity, what can be installed beats what cannot.
    usable = f"{a}.install_kind IS NULL OR {a}.install_kind = 'source', " if kind == "mcps" else ""
    sql = (
        f"CASE WHEN lower({a}.name) = ? OR {names} = ? THEN 0 "
        f"WHEN ' ' || {names} || ' ' LIKE ? THEN 1 "
        f"WHEN lower({a}.name) LIKE ? THEN 2 ELSE 3 END, "
        f"{pop.format(a=a)} DESC, {usable}{a}.name, {a}.id"
    )
    return sql, [low, key, f"% {key} %", f"%{low}%"]


def search_ids(
    db: Any,
    kind: str,
    q: str,
    where: list[str],
    params: list[Any],
    limit: int,
    offset: int,
    *,
    alias: str = "t",
    from_sql: Optional[str] = None,
    order: Optional[str] = None,
    need_total: bool = True,
) -> tuple[list[int], int]:
    """(ids in order, total). `where` uses `alias`. `order` overrides relevance (an explicit sort).

    `need_total=False` skips the exact `COUNT(*)` (expensive for a broad term like "ai", which
    matches a large share of a 250k-row table: the count scan costs about as much as the ranked
    SELECT itself). Callers that don't surface the total (e.g. /v1/search) should pass it. The
    returned `total` is then always just a 0/1 "did anything match" flag — never a real count,
    and never `len(ids)` either, so a future caller can't mistake it for page size or a real
    total. It's cheap to get: 1 whenever the page itself has rows, otherwise a LIMIT 1 existence
    check — still enough to drive the AND/OR fallback below correctly.
    """
    table = KINDS[kind][0]
    source = from_sql or f"{table} {alias}"

    def run(mode: str) -> tuple[list[int], int]:
        from_sql_, clause, match_params = _match(db, kind, q, alias, source, mode)
        conds = " AND ".join([*where, clause])
        all_params = [*params, *match_params]
        if order:
            order_sql, order_params = order, []
        else:
            order_sql, order_params = order_clause(kind, q, alias)
        rows = db.execute(
            f"SELECT {alias}.id FROM {from_sql_} WHERE {conds} ORDER BY {order_sql} LIMIT ? OFFSET ?",
            [*all_params, *order_params, limit, offset],
        ).fetchall()
        ids = [r[0] for r in rows]
        if need_total:
            total = db.execute(f"SELECT COUNT(*) FROM {from_sql_} WHERE {conds}", all_params).fetchone()[0]
        elif ids:
            total = 1
        else:
            exists = db.execute(f"SELECT 1 FROM {from_sql_} WHERE {conds} LIMIT 1", all_params).fetchone()
            total = 1 if exists else 0
        return ids, total

    ids, total = run("AND")
    # "postgres vector memory" with no row holding all three still deserves an answer.
    if not total and len(_tokens(q)) > 1:
        ids, total = run("OR")
    return ids, total


def fetch_in_order(db: Any, select_sql: str, ids: list[int]) -> list[Any]:
    """Rows for `ids`, in that order. `select_sql` must end with `WHERE <alias>.id IN `."""
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    rows = db.execute(f"{select_sql}({marks})", ids).fetchall()
    position = {row_id: i for i, row_id in enumerate(ids)}
    return sorted(rows, key=lambda r: position[r["id"]])
