#!/usr/bin/env python3
"""migrate_v3_fts.py — install SQLite FTS5 virtual tables for search.

Creates FTS5 mirrors of mcp_servers, agents, protocols, tools, skills (+ triggers to
keep them in sync). Indexed columns: name, description/summary, tags.

Idempotent: drops and recreates if `--force`, otherwise skips existing tables.

Usage:
    python3 -m api.scripts.migrate_v3_fts
    python3 -m api.scripts.migrate_v3_fts --force
"""

from __future__ import annotations

import argparse
import sys

from api.db import get_db


FTS_SPECS = [
    # (table, source, indexed_cols, source_pk)
    ("mcp_servers_fts", "mcp_servers", ["name", "description", "category", "tags"], "id"),
    ("agents_fts", "agents", ["name", "description", "category", "tags"], "id"),
    ("protocols_fts", "protocols", ["name", "summary", "tags", "slug"], "id"),
    ("tools_fts", "tools", ["name", "description", "category"], "id"),
    ("skills_fts", "skills", ["name", "description", "tags"], "id"),
]

# Columns the specs index that may not exist yet on legacy source tables.
# Ensured (PRAGMA + ALTER, idempotent) before any FTS (re)build.
_SOURCE_COLUMN_ENSURES = {
    "mcp_servers": ["tags"],
    "agents": ["tags"],
}


def _ensure_source_columns(db) -> None:
    for table, cols in _SOURCE_COLUMN_ENSURES.items():
        existing = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        for col in cols:
            if col not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")
                print(f"[add column] {table}.{col}")


def _fts_schema_matches(db, fts_name: str, cols: list[str]) -> bool:
    """True if the existing FTS table indexes exactly the spec's columns."""
    actual = [r[1] for r in db.execute(f"PRAGMA table_info({fts_name})")]
    return actual == cols


def install(force: bool = False, quiet: bool = False) -> None:
    def _log(msg: str) -> None:
        if not quiet:
            print(msg)

    db = get_db()
    try:
        # Verify FTS5 is available.
        try:
            db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS _fts5_probe USING fts5(x)"
            )
            db.execute("DROP TABLE IF EXISTS _fts5_probe")
        except Exception as e:
            print(f"FTS5 not available in this SQLite build: {e}", file=sys.stderr)
            sys.exit(1)

        _ensure_source_columns(db)

        for fts_name, source, cols, pk in FTS_SPECS:
            exists = db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (fts_name,),
            ).fetchone()

            if exists and not force and not _fts_schema_matches(db, fts_name, cols):
                # Schema drift (e.g. tags added in T-5.1): rebuild this table.
                _log(f"[drift] {fts_name} schema changed — rebuilding")
                force_table = True
            else:
                force_table = force

            if exists and force_table:
                _log(f"[force] drop {fts_name}")
                db.execute(f"DROP TABLE {fts_name}")
                # Triggers live on the source table — DROP TABLE on the FTS
                # shadow does not remove them; drop explicitly so the recreated
                # triggers carry the new column list.
                for suffix in ("ai", "ad", "au"):
                    db.execute(f"DROP TRIGGER IF EXISTS {fts_name}_{suffix}")
                exists = None

            if not exists:
                cols_sql = ", ".join(cols)
                db.execute(
                    f"CREATE VIRTUAL TABLE {fts_name} USING fts5("
                    f"  {cols_sql},"
                    f"  content='{source}',"
                    f"  content_rowid='{pk}',"
                    f"  tokenize='porter unicode61'"
                    f")"
                )
                db.execute(
                    f"INSERT INTO {fts_name}(rowid, {cols_sql}) "
                    f"SELECT {pk}, {cols_sql} FROM {source}"
                )

                # Sync triggers.
                col_list_new = ", ".join(f"new.{c}" for c in cols)
                col_list_old = ", ".join(f"old.{c}" for c in cols)
                db.executescript(f"""
                    CREATE TRIGGER IF NOT EXISTS {fts_name}_ai
                    AFTER INSERT ON {source} BEGIN
                        INSERT INTO {fts_name}(rowid, {cols_sql})
                        VALUES (new.{pk}, {col_list_new});
                    END;

                    CREATE TRIGGER IF NOT EXISTS {fts_name}_ad
                    AFTER DELETE ON {source} BEGIN
                        INSERT INTO {fts_name}({fts_name}, rowid, {cols_sql})
                        VALUES ('delete', old.{pk}, {col_list_old});
                    END;

                    CREATE TRIGGER IF NOT EXISTS {fts_name}_au
                    AFTER UPDATE ON {source} BEGIN
                        INSERT INTO {fts_name}({fts_name}, rowid, {cols_sql})
                        VALUES ('delete', old.{pk}, {col_list_old});
                        INSERT INTO {fts_name}(rowid, {cols_sql})
                        VALUES (new.{pk}, {col_list_new});
                    END;
                """)
                count = db.execute(f"SELECT COUNT(*) FROM {fts_name}").fetchone()[0]
                _log(f"[create] {fts_name} ({count} rows indexed)")
            else:
                count = db.execute(f"SELECT COUNT(*) FROM {fts_name}").fetchone()[0]
                _log(f"[skip]   {fts_name} (exists, {count} rows)")

        db.commit()

        # Compatible-clients column on mcp_servers (Phase 4.5 facet).
        cols_info = db.execute("PRAGMA table_info(mcp_servers)").fetchall()
        col_names = [c[1] for c in cols_info]
        if "compatible_clients" not in col_names:
            db.execute("ALTER TABLE mcp_servers ADD COLUMN compatible_clients TEXT")
            _log("[add column] mcp_servers.compatible_clients")
        else:
            _log("[skip] mcp_servers.compatible_clients (exists)")

        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--force", action="store_true", help="Drop existing FTS tables first")
    args = p.parse_args()
    install(force=args.force)
    print("OK")
