#!/usr/bin/env python3
"""migrate_v3_quests.py — create quests + quest_completions tables.

Idempotent: CREATE TABLE IF NOT EXISTS. Safe to re-run.
"""

from __future__ import annotations

from api.db import get_db


SCHEMA = """
CREATE TABLE IF NOT EXISTS quests (
  id INTEGER PRIMARY KEY,
  slug TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  description TEXT,
  protocol TEXT,
  reward_amount NUMERIC,
  reward_currency TEXT DEFAULT 'USDC',
  status TEXT DEFAULT 'active',           -- active | paused | ended
  verification_mode TEXT DEFAULT 'manual', -- manual | auto | hybrid
  instructions_md TEXT,
  acceptance_criteria TEXT,                -- JSON
  pool_total NUMERIC,
  pool_distributed NUMERIC DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now')),
  ends_at TEXT
);

CREATE INDEX IF NOT EXISTS quests_status_idx ON quests(status);
CREATE INDEX IF NOT EXISTS quests_protocol_idx ON quests(protocol);

CREATE TABLE IF NOT EXISTS quest_completions (
  id INTEGER PRIMARY KEY,
  quest_id INTEGER REFERENCES quests(id) ON DELETE CASCADE,
  submitter_identity TEXT,
  submitter_url TEXT,
  evidence_url TEXT,
  evidence_payload TEXT,                   -- JSON
  status TEXT DEFAULT 'pending',           -- pending | verified | rejected | paid
  reviewer_notes TEXT,
  payout_tx TEXT,
  ip_address TEXT,                         -- for rate-limit dedup
  created_at TEXT DEFAULT (datetime('now')),
  reviewed_at TEXT
);

CREATE INDEX IF NOT EXISTS quest_completions_quest_idx ON quest_completions(quest_id);
CREATE INDEX IF NOT EXISTS quest_completions_status_idx ON quest_completions(status);
"""


def run() -> None:
    db = get_db()
    try:
        db.executescript(SCHEMA)
        db.commit()
        tables = [
            r[0] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('quests','quest_completions')"
            )
        ]
        print(f"Tables ready: {tables}")
    finally:
        db.close()


if __name__ == "__main__":
    run()
    print("OK")
