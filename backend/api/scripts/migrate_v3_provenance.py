#!/usr/bin/env python3
"""migrate_v3_provenance.py — provenance + dedupe schema foundation (Phase F0).

Adds cross-source provenance columns so re-scrapes never overwrite the
original `source` label and duplicate rows can be merged safely:

- mcp_servers, tools, frameworks, agents:
    + source_url TEXT      (where this row came from)
    + sources TEXT         (JSON array of every source label vouching for it)
    + canonical_key TEXT   (dedupe identity, see api.scripts.ingest.dedupe)
    + ingested_at TEXT     (ISO UTC of first ingestion)
- skills: promoted to a standalone catalog table:
    + slug TEXT (UNIQUE, generated as <agent_slug>-<name-slug>, -2/-3 on clash)
    + url, source, source_url, stars, canonical_key
    agent_id stays as an optional link.

Backfills: sources = json_array(source), ingested_at = created_at
(registered_at for agents), canonical_key via dedupe.canonical_key().

Idempotent: every ALTER is guarded by PRAGMA table_info, every backfill only
touches NULL rows, indexes use IF NOT EXISTS. Safe to re-run any number of
times, including against the production DB.

Usage:
    python3 -m api.scripts.migrate_v3_provenance
"""

from __future__ import annotations

import re
import sqlite3
import sys

from api.db import get_db
from api.scripts.ingest.dedupe import canonical_key

# Tables that get the 4-column provenance pack, and which timestamp column
# backfills ingested_at.
PROVENANCE_TABLES = {
    "mcp_servers": "created_at",
    "tools": "created_at",
    "frameworks": "created_at",
    "agents": "registered_at",
}
PROVENANCE_COLS = ["source_url", "sources", "canonical_key", "ingested_at"]

SKILLS_NEW_COLS = [
    ("slug", "TEXT"),
    ("url", "TEXT"),
    ("source", "TEXT"),
    ("source_url", "TEXT"),
    ("stars", "INTEGER"),
    ("canonical_key", "TEXT"),
]

# canonical_key indexes: required on mcp/skills/tools, added on
# frameworks/agents too since merge_duplicates also groups those by key.
CANONICAL_INDEXES = {
    "idx_mcp_canonical": "mcp_servers",
    "idx_skills_canonical": "skills",
    "idx_tools_canonical": "tools",
    "idx_frameworks_canonical": "frameworks",
    "idx_agents_canonical": "agents",
}

_SLUGIFY_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str) -> str:
    return _SLUGIFY_RE.sub("-", (text or "").lower()).strip("-") or "skill"


def _col_names(db: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in db.execute(f"PRAGMA table_info({table})")}


def _add_columns(db: sqlite3.Connection) -> None:
    for table in PROVENANCE_TABLES:
        existing = _col_names(db, table)
        for col in PROVENANCE_COLS:
            if col not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")
                print(f"[add column] {table}.{col}")
            else:
                print(f"[skip] {table}.{col} (exists)")
    existing = _col_names(db, "skills")
    for col, typ in SKILLS_NEW_COLS:
        if col not in existing:
            db.execute(f"ALTER TABLE skills ADD COLUMN {col} {typ}")
            print(f"[add column] skills.{col}")
        else:
            print(f"[skip] skills.{col} (exists)")


def _backfill_skills_slugs(db: sqlite3.Connection) -> None:
    """Generate UNIQUE slugs for skills rows that lack one."""
    agent_slugs = {
        r[0]: r[1] for r in db.execute("SELECT id, slug FROM agents")
    }
    taken = {
        r[0] for r in db.execute(
            "SELECT slug FROM skills WHERE slug IS NOT NULL"
        )
    }
    rows = db.execute(
        "SELECT id, agent_id, name FROM skills WHERE slug IS NULL ORDER BY id"
    ).fetchall()
    made = 0
    for sid, agent_id, name in rows:
        if agent_id in agent_slugs:
            prefix = agent_slugs[agent_id]
        elif agent_id is not None:
            prefix = f"agent-{agent_id}"  # dangling FK fallback
        else:
            prefix = "skill"
        base = f"{prefix}-{slugify(name)}"
        slug, n = base, 2
        while slug in taken:
            slug = f"{base}-{n}"
            n += 1
        taken.add(slug)
        db.execute("UPDATE skills SET slug=? WHERE id=?", (slug, sid))
        made += 1
    print(f"[backfill] skills.slug: {made} generated, {len(rows) - made} kept")


def _backfill_provenance(db: sqlite3.Connection) -> None:
    for table, created_col in PROVENANCE_TABLES.items():
        n = db.execute(
            f"UPDATE {table} SET sources=json_array(source)"
            f" WHERE source IS NOT NULL AND sources IS NULL"
        ).rowcount
        print(f"[backfill] {table}.sources: {n} rows")
        n = db.execute(
            f"UPDATE {table} SET ingested_at={created_col}"
            f" WHERE ingested_at IS NULL AND {created_col} IS NOT NULL"
        ).rowcount
        print(f"[backfill] {table}.ingested_at: {n} rows")

        has_github = "github_url" in _col_names(db, table)
        sel = "id, url, github_url" if has_github else "id, url, NULL"
        rows = db.execute(
            f"SELECT {sel} FROM {table} WHERE canonical_key IS NULL"
        ).fetchall()
        keyed = 0
        for rid, url, gh in rows:
            key = canonical_key(url, gh if has_github else None)
            if key:
                db.execute(
                    f"UPDATE {table} SET canonical_key=? WHERE id=?", (key, rid)
                )
                keyed += 1
        print(f"[backfill] {table}.canonical_key: {keyed} keyed, "
              f"{len(rows) - keyed} unkeyed (no url)")

    # skills: canonical_key only (url; no github col). Per spec, skills does
    # NOT get sources/ingested_at — it is not a merge_duplicates target.
    rows = db.execute(
        "SELECT id, url FROM skills WHERE canonical_key IS NULL"
    ).fetchall()
    keyed = 0
    for rid, url in rows:
        key = canonical_key(url, None)
        if key:
            db.execute("UPDATE skills SET canonical_key=? WHERE id=?", (key, rid))
            keyed += 1
    print(f"[backfill] skills.canonical_key: {keyed} keyed, "
          f"{len(rows) - keyed} unkeyed (no url)")


def _create_indexes(db: sqlite3.Connection) -> None:
    for idx, table in CANONICAL_INDEXES.items():
        db.execute(
            f"CREATE INDEX IF NOT EXISTS {idx} ON {table}(canonical_key)"
        )
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_skills_slug ON skills(slug)"
    )
    print(f"[index] {', '.join(CANONICAL_INDEXES)} + idx_skills_slug (UNIQUE)")


def run(db: sqlite3.Connection | None = None) -> None:
    own = db is None
    if own:
        db = get_db()
    try:
        _add_columns(db)
        _backfill_skills_slugs(db)
        _backfill_provenance(db)
        _create_indexes(db)
        db.commit()
    finally:
        if own:
            db.close()


if __name__ == "__main__":
    run()
    print("OK")
    sys.exit(0)
