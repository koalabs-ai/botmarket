#!/usr/bin/env python3
"""migrate_v3_newsletter.py — create newsletter_subscribers table.

Idempotent: CREATE TABLE IF NOT EXISTS. Safe to re-run.
"""

from __future__ import annotations

from api.db import get_db


SCHEMA = """
CREATE TABLE IF NOT EXISTS newsletter_subscribers (
  id INTEGER PRIMARY KEY,
  email TEXT UNIQUE NOT NULL COLLATE NOCASE,
  source TEXT,                              -- ceiba.to | botmarket.bot | manual | ...
  status TEXT NOT NULL DEFAULT 'active',    -- active | unsubscribed | bounced
  ip_address TEXT,
  user_agent TEXT,
  confirmed_at TEXT,                        -- null = unconfirmed (double-opt-in support)
  confirm_token TEXT,                       -- single-use, for future confirm flow
  unsubscribe_token TEXT,                   -- single-use, for one-click unsub
  last_sent_at TEXT,                        -- when the last digest was delivered
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS newsletter_subscribers_status_idx
  ON newsletter_subscribers(status);
CREATE INDEX IF NOT EXISTS newsletter_subscribers_source_idx
  ON newsletter_subscribers(source);
"""


def run() -> None:
    db = get_db()
    try:
        db.executescript(SCHEMA)
        db.commit()
        rows = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='newsletter_subscribers'"
        ).fetchall()
        cols = db.execute("PRAGMA table_info(newsletter_subscribers)").fetchall()
        print(f"Table ready: {[r[0] for r in rows]}")
        print(f"Columns: {[c[1] for c in cols]}")
    finally:
        db.close()


if __name__ == "__main__":
    run()
    print("OK")
