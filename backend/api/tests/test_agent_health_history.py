"""/v1/agents/health-history — recorded daily uptime, never interpolated.

The agents table on the site draws a 7-day uptime sparkline from this. The point
of the test is the honesty contract: only days that have rows come back, a day
with zero probes reports uptime null rather than 0, and `through` names the real
newest day so the UI can label the range instead of implying "the last 7 days".
"""
import sqlite3

import pytest

import api.db


@pytest.fixture()
def seeded(client):
    """agent_health_daily is written by the probe roll-up, not by the app's own
    migrations, so the test creates it in the same temp DB the client is bound to."""
    conn = sqlite3.connect(api.db.DB_PATH)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS agent_health_daily (
            agent_slug TEXT NOT NULL, day TEXT NOT NULL,
            probes INTEGER NOT NULL, ok INTEGER NOT NULL,
            avg_latency_ms INTEGER, min_latency_ms INTEGER, max_latency_ms INTEGER,
            first_checked_at TEXT, last_checked_at TEXT,
            PRIMARY KEY (agent_slug, day));
        """
    )
    conn.executemany(
        "INSERT INTO agent_health_daily (agent_slug, day, probes, ok, avg_latency_ms) "
        "VALUES (?,?,?,?,?)",
        [
            ("alpha", "2026-10-15", 24, 24, 120),
            ("alpha", "2026-10-14", 24, 12, 300),
            ("alpha", "2026-10-13", 0, 0, None),
            ("alpha", "2026-10-12", 24, 0, None),
            # a gap: no 2026-10-11 row at all
            ("alpha", "2026-10-10", 24, 24, 90),
            ("beta", "2026-10-15", 12, 6, 700),
        ],
    )
    conn.commit()
    conn.close()
    return client


def test_returns_recorded_days_newest_first(seeded):
    body = seeded.get("/v1/agents/health-history", params={"slugs": "alpha", "days": 7}).json()
    days = [d["day"] for d in body["history"]["alpha"]]
    assert days == ["2026-10-15", "2026-10-14", "2026-10-13", "2026-10-12", "2026-10-10"]
    assert body["through"] == "2026-10-15"


def test_zero_probe_day_is_null_not_zero(seeded):
    body = seeded.get("/v1/agents/health-history", params={"slugs": "alpha"}).json()
    by_day = {d["day"]: d for d in body["history"]["alpha"]}
    assert by_day["2026-10-13"]["uptime"] is None     # nothing was measured
    assert by_day["2026-10-12"]["uptime"] == 0.0      # measured, all of it failed
    assert by_day["2026-10-15"]["uptime"] == 1.0


def test_days_caps_each_agent_independently(seeded):
    body = seeded.get("/v1/agents/health-history", params={"slugs": "alpha,beta", "days": 2}).json()
    assert [d["day"] for d in body["history"]["alpha"]] == ["2026-10-15", "2026-10-14"]
    assert [d["day"] for d in body["history"]["beta"]] == ["2026-10-15"]


def test_unknown_slug_is_absent_not_an_error(seeded):
    body = seeded.get("/v1/agents/health-history", params={"slugs": "nope"}).json()
    assert body == {"days": 7, "through": None, "history": {}}


def test_slugs_is_required(seeded):
    assert seeded.get("/v1/agents/health-history", params={"slugs": " , "}).status_code == 422
    assert seeded.get("/v1/agents/health-history").status_code == 422
