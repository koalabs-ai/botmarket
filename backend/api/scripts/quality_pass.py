#!/usr/bin/env python3
"""quality_pass.py — apply api.quality to the catalog. Deletes nothing; idempotent.

Runs at the end of run-ingest-weekly.sh, because scrapers refresh names and add rows.

Usage:
    python3 -m api.scripts.quality_pass            # report only
    python3 -m api.scripts.quality_pass --apply
"""

from __future__ import annotations

import argparse
import json
from collections import Counter

from api import quality
from api.db import get_db

_MCP_COLS = (
    "id, name, slug, description, url, github_url, category, install_command, author, stars, "
    "source, raw_name, install_kind, repo_status, tags"
)
_SKILL_COLS = "id, name, slug, description, url, stars, source, repo_status"

# The FTS triggers fired on every update, so a pass over 135k rows rewrote the whole index.
_FTS_TRIGGER = """
CREATE TRIGGER mcp_servers_fts_au
AFTER UPDATE OF name, description, category, tags ON mcp_servers BEGIN
    INSERT INTO mcp_servers_fts(mcp_servers_fts, rowid, name, description, category, tags)
    VALUES ('delete', old.id, old.name, old.description, old.category, old.tags);
    INSERT INTO mcp_servers_fts(rowid, name, description, category, tags)
    VALUES (new.id, new.name, new.description, new.category, new.tags);
END
"""


def _narrow_fts_trigger(db) -> None:
    row = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='trigger' AND name='mcp_servers_fts_au'"
    ).fetchone()
    if row and "UPDATE OF" not in row[0]:
        db.execute("DROP TRIGGER mcp_servers_fts_au")
        db.execute(_FTS_TRIGGER)


def seed_self(db) -> None:
    """A directory of MCP servers that is itself one should be findable in its own catalog."""
    db.execute(
        "INSERT INTO mcp_servers(name, slug, description, url, category, install_command, install_kind, "
        "author, source, status, sources) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(slug) DO UPDATE SET description=excluded.description, url=excluded.url, "
        "install_command=excluded.install_command, install_kind=excluded.install_kind",
        (
            "BotMarket",
            quality.SELF_SLUG,
            "Search MCP servers, agent skills, tools and A2A agents from your agent, with an install "
            "command for each one. Free, no signup, no token.",
            quality.SELF_URL,
            "search",
            quality.SELF_URL,
            "remote-http",
            "KOA Labs",
            "botmarket",
            "active",
            json.dumps(["botmarket"]),
        ),
    )


def apply_mcps(db, dry_run: bool) -> dict:
    cols = [c.strip() for c in _MCP_COLS.split(",")]
    rows = [dict(zip(cols, tuple(r))) for r in db.execute(
        f"SELECT {_MCP_COLS} FROM mcp_servers WHERE status='active'"
    )]
    decided = quality.decide_mcps(rows)
    report = {
        "rows": len(decided),
        "listed": sum(1 for r in decided if not r["_reason"]),
        "hidden": dict(Counter(r["_reason"] for r in decided if r["_reason"])),
        "install": dict(Counter(r["_kind"] or "none" for r in decided if not r["_reason"])),
        "names_fixed": sum(1 for r in decided if r["_raw_name"]),
        "categories_changed": sum(1 for r in decided if r["_category"] != r.get("category")),
        "general_left": sum(1 for r in decided if r["_category"] == "general" and not r["_reason"]),
        "scope": dict(Counter(r["_scope"] for r in decided)),
    }
    if dry_run:
        return report

    # Listing fields first: they do not touch the search index.
    db.executemany(
        "UPDATE mcp_servers SET listed=?, hidden_reason=?, duplicate_of=?, rank_stars=?, stars_scope=?, "
        "name_key=?, raw_name=?, install_kind=?, install_command=COALESCE(?, install_command) WHERE id=?",
        [(0 if r["_reason"] else 1, r["_reason"], r["_dup_of"], r["_rank"], r["_scope"], r["_key"],
          r["_raw_name"], r["_kind"], r["_command"], r["id"]) for r in decided],
    )
    db.executemany(
        "UPDATE mcp_servers SET github_url=? WHERE id=?",
        [(r["_github_url"], r["id"]) for r in decided if r.get("_github_url")],
    )
    # Only the rows that changed, because these two do rewrite index entries.
    db.executemany(
        "UPDATE mcp_servers SET name=?, category=? WHERE id=?",
        [(r["_name"], r["_category"], r["id"]) for r in decided
         if r["_name"] != r["name"] or r["_category"] != r.get("category")],
    )
    return report


def apply_skills(db, dry_run: bool) -> dict:
    cols = [c.strip() for c in _SKILL_COLS.split(",")]
    rows = [dict(zip(cols, tuple(r))) for r in db.execute(f"SELECT {_SKILL_COLS} FROM skills")]
    decided = quality.decide_skills(rows)
    report = {
        "rows": len(decided),
        "listed": sum(1 for r in decided if not r["_reason"]),
        "hidden": dict(Counter(r["_reason"] for r in decided if r["_reason"])),
        "scope": dict(Counter(r["_scope"] for r in decided)),
    }
    if not dry_run:
        db.executemany(
            "UPDATE skills SET listed=?, hidden_reason=?, duplicate_of=?, rank_stars=?, stars_scope=?, "
            "name_key=? WHERE id=?",
            [(0 if r["_reason"] else 1, r["_reason"], r["_dup_of"], r["_rank"], r["_scope"], r["_key"],
              r["id"]) for r in decided],
        )
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="write (default: report only)")
    args = ap.parse_args(argv)
    db = get_db()
    try:
        quality.ensure_schema(db)
        if args.apply:
            _narrow_fts_trigger(db)
            seed_self(db)
        out = {"mcps": apply_mcps(db, not args.apply), "skills": apply_skills(db, not args.apply)}
        if args.apply:
            db.commit()
        print(json.dumps(out, indent=2))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
