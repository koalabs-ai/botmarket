"""One-off correction for item ac03a6c7: github_repos.py (agents profile) set
protocol='a2a' on every crawled repo even though no agent-card.json was ever
fetched for them — a GitHub repo is code to install/run, not a callable A2A
endpoint. The ingest mapping is fixed in github_repos.py; this backfills the
rows it already wrote before the fix (source='github', no agent_card).

Idempotent: only rows that still say protocol='a2a' with no agent_card are
touched; re-running finds nothing left to do.

Usage (same DB resolution as the API and the other scripts: $BOTMARKET_DB,
else backend/data/botmarket.db):
    python -m api.scripts.backfill_github_agent_protocol            # dry-run
    python -m api.scripts.backfill_github_agent_protocol --apply    # writes

--apply first takes a consistent snapshot with SQLite's online backup API
(safe while the API or an ingest holds the DB, unlike a file copy), then runs
the UPDATE in one transaction, and prints before/after counts as the record.
"""
import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

DB_PATH = Path(os.environ.get("BOTMARKET_DB", str(Path(__file__).resolve().parents[2] / "data" / "botmarket.db")))

SELECT_SQL = (
    "SELECT id, slug FROM agents WHERE source = 'github' AND protocol = 'a2a' "
    "AND (agent_card IS NULL OR agent_card = '')"
)
# Re-checked inside the UPDATE itself (not just the earlier SELECT) so a
# concurrent ingest run that changed a row between SELECT and UPDATE can't
# have its write silently clobbered.
UPDATE_SQL = (
    "UPDATE agents SET protocol = 'web' WHERE id = ? AND source = 'github' "
    "AND protocol = 'a2a' AND (agent_card IS NULL OR agent_card = '')"
)


def _collect(conn: sqlite3.Connection) -> list[tuple[int, str]]:
    return list(conn.execute(SELECT_SQL).fetchall())


def _backup(conn: sqlite3.Connection, db_path: str) -> Path:
    src = Path(db_path)
    dst = src.with_name(f"{src.stem}.pre-agent-protocol-backfill-{time.strftime('%Y%m%d%H%M%S')}{src.suffix}")
    out = sqlite3.connect(dst)
    try:
        conn.backup(out)
    finally:
        out.close()
    return dst


def _counts(conn: sqlite3.Connection) -> list[tuple[str, str, int]]:
    return list(conn.execute(
        "SELECT COALESCE(source,''), COALESCE(protocol,''), COUNT(*) FROM agents "
        "GROUP BY 1, 2 ORDER BY 3 DESC"
    ).fetchall())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write changes (default: dry-run)")
    parser.add_argument("--db", default=str(DB_PATH))
    args = parser.parse_args()

    if not Path(args.db).exists():
        print(f"no such DB: {args.db}", file=sys.stderr)
        return 2
    conn = sqlite3.connect(args.db)
    rows = _collect(conn)

    print(f"{'APPLY' if args.apply else 'DRY-RUN'} — against {args.db}")
    print(f"  agents: {len(rows)} rows source='github' protocol='a2a' with no agent_card -> 'web'")
    for _id, slug in rows[:10]:
        print(f"  [agents] {slug}: a2a -> web")

    if args.apply:
        before = _counts(conn)
        backup_path = _backup(conn, args.db)
        print(f"\nBacked up {args.db} -> {backup_path}")
        with conn:
            cur = conn.executemany(UPDATE_SQL, [(aid,) for aid, _ in rows])
        print(f"Applied {cur.rowcount if cur.rowcount >= 0 else len(rows)} updates (of {len(rows)} candidates).")
        print(f"before: {before}")
        print(f"after:  {_counts(conn)}")
    else:
        print("\nDry-run only; pass --apply to write.")

    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
