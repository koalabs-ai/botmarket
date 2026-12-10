"""Tests for api/scripts/traffic_report.py — the external-callers KPI."""

from __future__ import annotations

import sqlite3

import pytest

from api import access_log
from api.scripts import traffic_report


@pytest.fixture()
def db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    access_log.ensure_schema(conn)
    yield conn
    conn.close()


def _insert(db, ts, ua_class, route_kind, client_ip_hash):
    db.execute(
        access_log.INSERT_SQL,
        (ts, "GET", "/v1/mcps", 200, 10, ua_class, "", client_ip_hash, route_kind),
    )
    db.commit()


def test_kpi_counts_each_client_once_even_across_categories(db):
    # Same client hash hits both a qualifying route and an excluded one
    # (bot/well-known) the same day -> must be counted once, not duplicated
    # by summing per-group counts.
    _insert(db, "2026-11-15T01:00:00+00:00", "human", "api", "same-client")
    _insert(db, "2026-11-15T02:00:00+00:00", "unknown", "mcp", "same-client")
    _insert(db, "2026-11-15T03:00:00+00:00", "bot", "well-known", "same-client")
    _insert(db, "2026-11-15T04:00:00+00:00", "human", "api", "other-client")
    assert traffic_report.external_callers_per_week(db, as_of="2026-11-16") == 2


def test_kpi_excludes_koa_internal_and_old_rows(db):
    _insert(db, "2026-11-15T01:00:00+00:00", "koa-internal", "api", "hub")
    db.execute(
        access_log.INSERT_SQL,
        ("2026-10-01T01:00:00+00:00", "GET", "/v1/mcps", 200, 10, "human", "", "old", "api"),
    )
    db.commit()
    assert traffic_report.external_callers_per_week(db, as_of="2026-11-16") == 0


def test_kpi_excludes_rows_after_as_of(db):
    _insert(db, "2026-11-17T01:00:00+00:00", "human", "api", "future-client")
    assert traffic_report.external_callers_per_week(db, as_of="2026-11-16") == 0
