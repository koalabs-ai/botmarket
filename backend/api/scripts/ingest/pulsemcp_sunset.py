#!/usr/bin/env python3
"""pulsemcp_sunset.py — freeze the pulsemcp source; the upstream API is dead.

Background (verified live 2026-08-01):
    The v0beta API that fed the 273 ``source='pulsemcp'`` rows is being
    sunset. ``GET https://api.pulsemcp.com/v0beta/servers`` responds::

        {"error": {"code": "API_SUNSET", "message": "... September 2026:
         Fully sunset (100%). Please migrate to our v0.1 API at /api ..."}}

    The replacement ``GET https://api.pulsemcp.com/v0.1/servers`` exists but
    rejects anonymous traffic with::

        {"error": "Invalid or missing API key", "code": "unauthorized",
         "details": {"header": "X-API-Key"}}

    and https://www.pulsemcp.com/api documents the v0.1 Sub-Registry API as
    partner-only ("working directly with partners ... contact us"), i.e.
    there is NO public anonymous API to migrate to. Decision (task T-3.1,
    option b): freeze the existing rows instead of scraping.

What this script does (and nothing more):
    UPDATE mcp_servers SET status='deprecated'
    WHERE source='pulsemcp' AND status='active'

    - No migration needed: ``mcp_servers.status TEXT DEFAULT 'active'`` is
      part of the original schema and every public listing query in
      ``api/main.py`` filters ``status='active'``, so 'deprecated' rows drop
      out of the catalog automatically while remaining in the DB (nothing
      is deleted; the FTS sync triggers keep the index consistent).
    - Only the primary label is targeted. Rows from other sources that
      carry 'pulsemcp' inside their merged ``sources`` JSON stay active —
      they are kept fresh by their own scraper.
    - Idempotent: a rerun marks 0 rows.

CLI mirrors ingest.dedupe: dry-run is the default, ``--apply`` writes.

Usage:
    python3 -m api.scripts.ingest.pulsemcp_sunset              # report only
    python3 -m api.scripts.ingest.pulsemcp_sunset --verbose    # per-row list
    python3 -m api.scripts.ingest.pulsemcp_sunset --apply      # mark rows
"""

from __future__ import annotations

import argparse
import sqlite3
import sys

from api.db import get_db

SOURCE_LABEL = "pulsemcp"
DEPRECATED_STATUS = "deprecated"

_WHERE = "source = ? AND status = 'active'"


def mark_deprecated(
    conn: sqlite3.Connection,
    table: str = "mcp_servers",
    *,
    dry_run: bool = True,
    verbose: bool = False,
) -> dict[str, int]:
    """Mark active pulsemcp rows as deprecated. Returns a counts dict."""
    rows = conn.execute(
        f"SELECT id, slug FROM {table} WHERE {_WHERE} ORDER BY id",
        (SOURCE_LABEL,),
    ).fetchall()
    total = conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE source = ?",
        (SOURCE_LABEL,),
    ).fetchone()[0]
    if verbose:
        for r in rows:
            print(f"  [deprecate] {r['slug']}")
    if not dry_run and rows:
        conn.execute(
            f"UPDATE {table} SET status = ? WHERE {_WHERE}",
            (DEPRECATED_STATUS, SOURCE_LABEL),
        )
    return {
        "scanned": total,
        "deprecated": len(rows),
        "already_deprecated": total - len(rows),
    }


def summary_line(counts: dict[str, int]) -> str:
    return (
        f"source={SOURCE_LABEL}-sunset scanned={counts['scanned']} "
        f"deprecated={counts['deprecated']} "
        f"already_deprecated={counts['already_deprecated']} errors=0"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m api.scripts.ingest.pulsemcp_sunset",
        description="Freeze pulsemcp rows (status='deprecated'); the upstream "
                    "API is sunset and its v0.1 replacement is partner-only.",
    )
    parser.add_argument("--apply", action="store_true",
                        help="perform the UPDATE (default is dry-run)")
    parser.add_argument("--dry-run", action="store_true",
                        help="report only (default; kept for explicitness)")
    parser.add_argument("--verbose", action="store_true",
                        help="list every row that would be marked")
    args = parser.parse_args(argv)

    dry = not args.apply
    try:
        db = get_db()
        db.execute("SELECT 1")
    except Exception as exc:
        print(f"error: DB unreachable: {exc}", file=sys.stderr)
        return 2

    try:
        counts = mark_deprecated(db, dry_run=dry, verbose=args.verbose)
        line = summary_line(counts)
        if dry:
            db.rollback()
            print(f"{line} (dry-run, nothing written; use --apply)")
        else:
            db.commit()
            print(line)
        return 0
    except Exception as exc:  # noqa: BLE001 — CLI boundary
        db.rollback()
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
