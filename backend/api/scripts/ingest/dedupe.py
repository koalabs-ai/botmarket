#!/usr/bin/env python3
"""dedupe.py — canonical identity keys + cross-source duplicate merging.

The same MCP server (or tool/framework/agent) can exist several times in the
catalog, once per scraper source (``smithery-``, ``pulse-``, ``glama-`` slug
prefixes). Rows that share a ``canonical_key`` are the same entity; this
module merges them into one, keeping provenance in the ``sources`` JSON
array and NEVER overwriting the kept row's original ``source`` label.

Canonicalization rules (``canonical_key``):
    1. Prefer ``github_url`` over ``url``.
    2. Lowercase; strip scheme (``http://``, ``https://``, ``git://``...);
       rewrite SCP-style ``git@host:path`` to ``host/path``.
    3. Drop query string / fragment; strip leading/trailing ``/``.
    4. Strip leading ``www.``.
    5. Strip trailing ``.git``.
    6. Collapse a ``github.com/`` prefix to bare ``owner/repo``.
    Returns None when both inputs are empty.

FTS note: mcp_servers / agents / tools have content-linked FTS5 tables with
sync triggers (see migrate_v3_fts.py), so DELETEs issued here propagate to
the FTS index automatically. frameworks and skills have no FTS mirror —
nothing to clean up. No standalone rebuild is required after merging.

Usage:
    python3 -m api.scripts.ingest.dedupe --dry-run          # report only (default)
    python3 -m api.scripts.ingest.dedupe --apply            # merge in one transaction
    python3 -m api.scripts.ingest.dedupe --table mcp_servers --apply
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from typing import Any

from api.db import get_db

_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*://")
_GIT_SCP_RE = re.compile(r"^git@([^:]+):")

# Per-table merge config. Tables without a `stars` column pick the keeper by
# earliest created timestamp only. `agents` timestamps live in registered_at.
TABLES: dict[str, dict[str, Any]] = {
    "mcp_servers": {"created_col": "created_at", "has_stars": True},
    "tools": {"created_col": "created_at", "has_stars": False},
    "frameworks": {"created_col": "created_at", "has_stars": True},
    "agents": {"created_col": "registered_at", "has_stars": False},
}


def canonical_key(url: str | None, github_url: str | None = None) -> str | None:
    """Stable identity key for a catalog row (see module docstring)."""
    raw = (github_url or "").strip() or (url or "").strip()
    if not raw:
        return None
    s = raw.lower()
    s = _GIT_SCP_RE.sub(r"\1/", s)  # git@github.com:owner/repo -> github.com/owner/repo
    s = _SCHEME_RE.sub("", s)
    s = s.split("?", 1)[0].split("#", 1)[0]
    s = s.strip("/")
    if s.startswith("www."):
        s = s[4:]
    if s.endswith(".git"):
        s = s[:-4].rstrip("/")
    if s.startswith("github.com/"):
        s = s[len("github.com/"):].strip("/")
    return s or None


def _col_names(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _row_sources(row: sqlite3.Row) -> list[str]:
    """All source labels vouching for a row: parsed `sources` + legacy `source`."""
    out: list[str] = []
    raw = row["sources"]
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                out.extend(str(s) for s in parsed if s)
        except (ValueError, TypeError):
            pass
    if row["source"] and row["source"] not in out:
        out.append(row["source"])
    return out


def merge_duplicates(
    conn: sqlite3.Connection, table: str, dry_run: bool = True
) -> dict[str, Any]:
    """Merge rows in `table` that share a canonical_key.

    Keeper per group: highest stars (tie -> earliest created col -> lowest id).
    Merged into the keeper: ``sources`` = deduped union of the whole group,
    ``stars`` = MAX, ``description`` = longest non-empty, ``ingested_at`` =
    earliest, ``category`` = keeper's if set else first non-empty in group.
    The keeper's original ``source`` label is preserved as-is. Non-keeper
    rows are DELETEd (FTS sync triggers handle the search index).

    Monorepo guard: a group where two or more members share the same
    ``source`` label is ambiguous — that is how monorepos appear (e.g. 17
    distinct official servers all pointing at ``modelcontextprotocol/servers``).
    Such groups are SKIPPED (reported under ``skipped_groups``), never merged.

    Requires the provenance columns from migrate_v3_provenance; raises
    RuntimeError if they are missing. Returns a report dict.
    """
    if table not in TABLES:
        raise ValueError(f"unsupported table: {table!r} (expected one of {sorted(TABLES)})")
    cfg = TABLES[table]
    created = cfg["created_col"]

    cols = _col_names(conn, table)
    missing = {"canonical_key", "sources", "ingested_at"} - cols
    if missing:
        raise RuntimeError(
            f"{table} is missing provenance columns {sorted(missing)}; "
            "run `python3 -m api.scripts.migrate_v3_provenance` first"
        )

    star_expr = "stars" if cfg["has_stars"] else "NULL AS stars"
    total = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    before = Counter(
        r[0] for r in conn.execute(
            f"SELECT COALESCE(source, '(null)') FROM {table}"
        ).fetchall()
    )

    rows = conn.execute(
        f"SELECT id, canonical_key, source, sources, description, category,"
        f" ingested_at, {created} AS created, {star_expr} FROM {table}"
        f" WHERE canonical_key IS NOT NULL AND canonical_key != ''"
    ).fetchall()
    groups: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        groups.setdefault(r["canonical_key"], []).append(r)

    def sort_key(r: sqlite3.Row) -> tuple:
        stars = r["stars"] if r["stars"] is not None else 0
        return (-stars, r["created"] or "9999", r["id"])
    merged_groups: list[dict[str, Any]] = []
    skipped_groups: list[dict[str, Any]] = []
    deleted = 0
    deleted_sources: list[str] = []
    for key, members in sorted(groups.items()):
        if len(members) < 2:
            continue
        # Monorepo guard: same-source members = distinct entities sharing a
        # repo URL, not duplicates. Skip, don't merge.
        labels = [m["source"] or "(null)" for m in members]
        if len(set(labels)) != len(labels):
            skipped_groups.append(
                {
                    "canonical_key": key,
                    "ids": [m["id"] for m in members],
                    "reason": "same-source members (likely monorepo)",
                }
            )
            continue
        members.sort(key=sort_key)
        keep, rest = members[0], members[1:]

        union: list[str] = []
        for m in members:
            for s in _row_sources(m):
                if s not in union:
                    union.append(s)
        stars = max((m["stars"] or 0) for m in members)
        description = max(
            (m["description"] for m in members if m["description"]),
            key=len,
            default=keep["description"],
        )
        ingested = min(
            (m["ingested_at"] or m["created"] or "9999") for m in members
        )
        if ingested == "9999":
            ingested = None
        category = keep["category"] or next(
            (m["category"] for m in members if m["category"]), None
        )

        merged_groups.append(
            {
                "canonical_key": key,
                "keep_id": keep["id"],
                "merged_ids": [m["id"] for m in rest],
                "sources": union,
            }
        )
        deleted += len(rest)
        deleted_sources.extend(m["source"] or "(null)" for m in rest)

        if not dry_run:
            # `source` intentionally untouched: the keeper's first label wins.
            if cfg["has_stars"]:
                conn.execute(
                    f"UPDATE {table} SET sources=?, stars=?, description=?,"
                    f" ingested_at=?, category=? WHERE id=?",
                    (json.dumps(union), stars, description, ingested,
                     category, keep["id"]),
                )
            else:
                conn.execute(
                    f"UPDATE {table} SET sources=?, description=?,"
                    f" ingested_at=?, category=? WHERE id=?",
                    (json.dumps(union), description, ingested,
                     category, keep["id"]),
                )
            conn.executemany(
                f"DELETE FROM {table} WHERE id=?", [(m["id"],) for m in rest]
            )

    if dry_run:
        # Projected: keeper labels survive, merged rows' labels disappear.
        after = before - Counter(deleted_sources)
    else:
        after = Counter(
            r[0] for r in conn.execute(
                f"SELECT COALESCE(source, '(null)') FROM {table}"
            ).fetchall()
        )

    return {
        "table": table,
        "dry_run": dry_run,
        "rows_total": total,
        "rows_with_key": len(rows),
        "duplicate_groups": len(merged_groups),
        "rows_merged": deleted,
        "rows_after": total - deleted,
        "groups": merged_groups,
        "skipped_groups": skipped_groups,
        "sources_before": dict(before),
        "sources_after": dict(after),
    }


def _print_report(rep: dict[str, Any]) -> None:
    mode = "DRY-RUN" if rep["dry_run"] else "APPLIED"
    print(f"[{mode}] {rep['table']}: rows={rep['rows_total']} "
          f"keyed={rep['rows_with_key']} dup_groups={rep['duplicate_groups']} "
          f"rows_merged={rep['rows_merged']} rows_after={rep['rows_after']}")
    for g in rep["groups"]:
        print(f"  {g['canonical_key']}: keep id={g['keep_id']} "
              f"merge ids={g['merged_ids']} sources={g['sources']}")
    for g in rep["skipped_groups"]:
        print(f"  SKIP {g['canonical_key']}: ids={g['ids']} ({g['reason']})")
    if rep["duplicate_groups"]:
        print(f"  sources before: {rep['sources_before']}")
        print(f"  sources after:  {rep['sources_after']}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--apply", action="store_true",
                   help="perform the merge inside a transaction (default is dry-run)")
    p.add_argument("--dry-run", action="store_true",
                   help="report only (default; kept for explicitness)")
    p.add_argument("--table", action="append", choices=sorted(TABLES),
                   help="restrict to one table (repeatable); default: all")
    args = p.parse_args(argv)

    dry = not args.apply
    tables = args.table or list(TABLES)

    db = get_db()
    try:
        reports = []
        if not dry:
            db.execute("BEGIN")
        try:
            for t in tables:
                reports.append(merge_duplicates(db, t, dry_run=dry))
            if not dry:
                db.commit()
        except Exception:
            if not dry:
                db.rollback()
            raise

        for rep in reports:
            _print_report(rep)
        if dry:
            print("dry-run: nothing written (use --apply to merge)")
        return 0
    except Exception as e:  # noqa: BLE001 — CLI boundary
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
