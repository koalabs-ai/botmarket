"""Tests for api/scripts/traffic_rollup.py — access_log -> traffic_daily."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

from api import access_log
from api.scripts import traffic_rollup


@pytest.fixture()
def db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    access_log.ensure_schema(conn)
    traffic_rollup.ensure_schema(conn)
    yield conn
    conn.close()


def _insert(db, ts, ua_class, route_kind, status=200, duration_ms=10, client_ip_hash="c1"):
    db.execute(
        access_log.INSERT_SQL,
        (ts, "GET", "/v1/mcps", status, duration_ms, ua_class, "", client_ip_hash, route_kind),
    )
    db.commit()


def test_rollup_day_groups_by_ua_class_and_route_kind(db):
    _insert(db, "2026-11-10T01:00:00+00:00", "human", "api", duration_ms=10, client_ip_hash="a")
    _insert(db, "2026-11-10T02:00:00+00:00", "human", "api", duration_ms=20, client_ip_hash="b")
    _insert(db, "2026-11-10T03:00:00+00:00", "bot", "mcp", duration_ms=5, client_ip_hash="c")
    n = traffic_rollup.rollup_day(db, "2026-11-10")
    assert n == 2
    rows = {
        (r["ua_class"], r["route_kind"]): r
        for r in db.execute("SELECT * FROM traffic_daily WHERE day='2026-11-10'")
    }
    human_api = rows[("human", "api")]
    assert human_api["requests"] == 2
    assert human_api["distinct_clients"] == 2
    bot_mcp = rows[("bot", "mcp")]
    assert bot_mcp["requests"] == 1
    assert bot_mcp["distinct_clients"] == 1


def test_rollup_day_counts_errors_and_percentiles(db):
    for dur in (10, 20, 30, 40, 50):
        _insert(db, "2026-11-11T01:00:00+00:00", "human", "api", duration_ms=dur, client_ip_hash="x")
    _insert(db, "2026-11-11T02:00:00+00:00", "human", "api", status=500, duration_ms=999, client_ip_hash="x")
    traffic_rollup.rollup_day(db, "2026-11-11")
    row = db.execute(
        "SELECT requests, errors, p50_ms, p95_ms FROM traffic_daily "
        "WHERE day='2026-11-11' AND ua_class='human' AND route_kind='api'"
    ).fetchone()
    assert row["requests"] == 6
    assert row["errors"] == 1
    assert row["p50_ms"] in (30, 40)  # median of [10,20,30,40,50,999]
    assert row["p95_ms"] == 999


def test_rollup_day_is_idempotent(db):
    _insert(db, "2026-11-12T01:00:00+00:00", "human", "api", client_ip_hash="a")
    _insert(db, "2026-11-12T02:00:00+00:00", "human", "api", client_ip_hash="b")
    traffic_rollup.rollup_day(db, "2026-11-12")
    traffic_rollup.rollup_day(db, "2026-11-12")
    rows = db.execute("SELECT COUNT(*) AS n FROM traffic_daily WHERE day='2026-11-12'").fetchone()
    assert rows["n"] == 1
    row = db.execute(
        "SELECT requests FROM traffic_daily WHERE day='2026-11-12' AND ua_class='human' AND route_kind='api'"
    ).fetchone()
    assert row["requests"] == 2


def test_rollup_day_drops_stale_groups(db):
    _insert(db, "2026-11-13T01:00:00+00:00", "human", "api", client_ip_hash="a")
    _insert(db, "2026-11-13T02:00:00+00:00", "bot", "mcp", client_ip_hash="b")
    traffic_rollup.rollup_day(db, "2026-11-13")
    assert db.execute(
        "SELECT COUNT(*) AS n FROM traffic_daily WHERE day='2026-11-13'"
    ).fetchone()["n"] == 2
    # Source rows for the bot/mcp group are gone (e.g. pruned) -> recompute
    # must drop the stale traffic_daily row, not leave it behind.
    db.execute("DELETE FROM access_log WHERE ua_class='bot'")
    db.commit()
    traffic_rollup.rollup_day(db, "2026-11-13")
    rows = db.execute(
        "SELECT ua_class, route_kind FROM traffic_daily WHERE day='2026-11-13'"
    ).fetchall()
    assert [(r["ua_class"], r["route_kind"]) for r in rows] == [("human", "api")]


def test_rollup_recent_covers_today_and_yesterday(db):
    now = datetime(2026, 11, 15, 12, 0, 0, tzinfo=timezone.utc)
    _insert(db, "2026-11-15T01:00:00+00:00", "human", "api", client_ip_hash="a")
    _insert(db, "2026-11-14T23:00:00+00:00", "bot", "mcp", client_ip_hash="b")
    traffic_rollup.rollup_recent(db, days=2, now=now)
    days = {r["day"] for r in db.execute("SELECT DISTINCT day FROM traffic_daily")}
    assert days == {"2026-11-15", "2026-11-14"}
