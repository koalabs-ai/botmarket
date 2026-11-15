"""Probe cadence (api/health.py): long-dead agents go to a daily rotation,
nobody is dropped, and the summary judges freshness by each agent's rotation."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from api import health
from api.scripts import health_probe

NOW = datetime.now(timezone.utc)


def ago(**kw) -> str:
    return health.iso(NOW - timedelta(**kw))


def make_db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE agents (slug TEXT, url TEXT, status TEXT DEFAULT 'active', health_ok INTEGER,"
        " health_latency_ms INTEGER, health_checked_at TEXT)"
    )
    health.ensure_schema(db)
    db.execute(health_probe.HISTORY_DDL)
    return db


def add(db, slug, ok, checked, fails, url="https://x.example"):
    db.execute(
        "INSERT INTO agents(slug, url, health_ok, health_checked_at, consecutive_failures) VALUES (?,?,?,?,?)",
        (slug, url, ok, checked, fails),
    )


def test_ensure_schema_is_idempotent():
    db = make_db()
    health.ensure_schema(db)
    cols = [r[1] for r in db.execute("PRAGMA table_info(agents)")]
    assert cols.count("consecutive_failures") == 1


def test_selection_keeps_live_recent_and_new_hourly_and_dead_daily():
    db = make_db()
    add(db, "alive", 1, ago(hours=1), 0)
    add(db, "recently-down", 0, ago(hours=1), 5)
    add(db, "never-checked", None, None, 0)
    add(db, "dead-checked-2h-ago", 0, ago(hours=2), health.DEAD_AFTER)
    add(db, "dead-checked-25h-ago", 0, ago(hours=25), health.DEAD_AFTER + 300)
    add(db, "dead-checked-23h55m-ago", 0, ago(hours=23, minutes=55), health.DEAD_AFTER)  # timer jitter
    add(db, "no-url", 0, None, 0, url="")
    agents, deferred = health_probe.select_agents(db)
    slugs = {s for s, _ in agents}
    assert slugs == {"alive", "recently-down", "never-checked", "dead-checked-25h-ago", "dead-checked-23h55m-ago"}
    assert deferred == 1  # dead-checked-2h-ago waits; nobody is removed
    # stalest first: never-checked leads
    assert agents[0][0] == "never-checked"
    all_agents, none_deferred = health_probe.select_agents(db, probe_all_agents=True)
    assert len(all_agents) == 6 and none_deferred == 0


def test_backfill_counts_failures_since_last_success():
    db = make_db()
    for slug in ("a", "b", "c"):
        add(db, slug, 0, ago(hours=1), 0)
    rows = [("a", 1, ago(hours=10)), ("a", 0, ago(hours=9)), ("a", 0, ago(hours=8)),
            ("b", 0, ago(hours=3)), ("b", 0, ago(hours=2)), ("b", 0, ago(hours=1)),
            ("c", 0, ago(hours=5)), ("c", 1, ago(hours=4))]
    db.executemany("INSERT INTO agent_health_history(agent_slug, ok, checked_at) VALUES (?,?,?)", rows)
    health_probe.backfill_failures(db)
    got = dict(db.execute("SELECT slug, consecutive_failures FROM agents"))
    assert got == {"a": 2, "b": 3, "c": 0}


def test_stale_window_follows_rotation():
    db = make_db()
    add(db, "alive-fresh", 1, ago(minutes=50), 0)
    add(db, "alive-old", 1, ago(hours=3), 0)
    add(db, "dead-20h", 0, ago(hours=20), health.DEAD_AFTER)
    add(db, "dead-30h", 0, ago(hours=30), health.DEAD_AFTER)
    add(db, "down-recent-3h", 0, ago(hours=3), 3)
    cond = health.stale_condition()
    stale = {r[0] for r in db.execute(f"SELECT slug FROM agents WHERE {cond}", health.stale_params())}
    assert stale == {"alive-old", "dead-30h", "down-recent-3h"}
