"""Tests for the BotMarket freshness alarm (item 0e41eef5)."""

import sqlite3
from datetime import datetime, timedelta, timezone

from api.scripts import freshness_check as fc

NOW = datetime(2026, 11, 15, tzinfo=timezone.utc)


def _conn_with_sources(rows):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE mcp_servers (source TEXT, ingested_at TEXT)")
    conn.executemany("INSERT INTO mcp_servers (source, ingested_at) VALUES (?, ?)", rows)
    return conn


def _conn_with_row_count(n):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE mcp_servers (id INTEGER)")
    conn.executemany("INSERT INTO mcp_servers VALUES (?)", [(i,) for i in range(n)])
    return conn


def test_source_stale_14_days_alarms():
    stale = (NOW - timedelta(days=15)).isoformat()
    conn = _conn_with_sources([("testsource", stale)])
    alarms = fc.check_sources(conn, "mcp_servers", now=NOW, scheduled_labels={"testsource"})
    assert len(alarms) == 1
    assert alarms[0]["condition"] == "source_stale"
    assert alarms[0]["source"] == "testsource"


def test_source_fresh_no_alarm():
    fresh = (NOW - timedelta(days=3)).isoformat()
    conn = _conn_with_sources([("testsource", fresh)])
    alarms = fc.check_sources(conn, "mcp_servers", now=NOW, scheduled_labels={"testsource"})
    assert alarms == []


def test_removed_source_never_alarms():
    # aiagentsdirectory is in the real REMOVED_SOURCES policy list — it is
    # expected to be stale forever and must never fire.
    stale = (NOW - timedelta(days=60)).isoformat()
    conn = _conn_with_sources([("aiagentsdirectory", stale)])
    alarms = fc.check_sources(conn, "mcp_servers", now=NOW, scheduled_labels={"aiagentsdirectory"})
    assert alarms == []


def test_legacy_source_never_alarms_even_if_stale():
    # Not removed-on-purpose, just no scheduled ingester refreshes it any
    # more (item 0e41eef5 follow-up, lane B9) — must not fire either.
    stale = (NOW - timedelta(days=60)).isoformat()
    conn = _conn_with_sources([("legacysource", stale)])
    alarms = fc.check_sources(conn, "mcp_servers", now=NOW, scheduled_labels={"testsource"})
    assert alarms == []


def test_scheduled_source_alarms_by_default():
    # Default (no scheduled_labels passed) derives the real set from the
    # actual run-ingest-*.sh scripts and api.scripts.ingest modules —
    # "github" is produced by github_repos.py, invoked daily.
    stale = (NOW - timedelta(days=60)).isoformat()
    conn = _conn_with_sources([("github", stale)])
    alarms = fc.check_sources(conn, "mcp_servers", now=NOW)
    assert len(alarms) == 1
    assert alarms[0]["source"] == "github"


def test_legacy_source_not_alarmed_by_default():
    # "pulsemcp" IS invoked by run-ingest-weekly.sh (pulsemcp_sunset), but
    # that module only flips `status`, never `ingested_at` — it must not
    # count as a live ingester.
    stale = (NOW - timedelta(days=60)).isoformat()
    conn = _conn_with_sources([("pulsemcp", stale)])
    alarms = fc.check_sources(conn, "mcp_servers", now=NOW)
    assert alarms == []


def test_scheduled_source_labels_picks_up_module_named_in_scripts():
    labels = fc.scheduled_source_labels()
    assert "github" in labels  # github_repos.py, run-ingest-daily.sh
    assert "mcp-registry" in labels  # mcp_registry.py, run-ingest-weekly.sh SOURCES
    assert "npm" in labels  # npm_mcp.py, explicit weekly call
    assert "pulsemcp" not in labels  # pulsemcp_sunset.py never refreshes ingested_at


def test_legacy_source_labels_excludes_removed_and_scheduled():
    legacy = fc.legacy_source_labels()
    assert "github" not in legacy  # scheduled
    assert "aiagentsdirectory" not in legacy  # already in REMOVED_SOURCES
    assert "pulsemcp" in legacy  # scheduled script calls it, but never refreshes


def test_run_ingest_daily_already_calls_freshness_check():
    # freshness_check runs daily since PR #1699 (item 0e41eef5, merged and
    # live on the server-pub before this follow-up): nothing in THIS change touches
    # run-ingest-daily.sh — the call is already there. Pinned here as code,
    # not prose, so the claim can't drift from what the script does.
    daily_script = fc.SCHEDULE_SCRIPTS[0]
    assert daily_script.name == "run-ingest-daily.sh"
    assert "-m api.scripts.freshness_check" in daily_script.read_text()


def test_table_drop_25pct_alarms():
    state = {"tables": {"mcp_servers": [{"checked_at": "x", "count": 100}]}, "sources": {}}
    conn = _conn_with_row_count(75)
    alarms, count = fc.check_table_drop(conn, "mcp_servers", state)
    assert count == 75
    assert len(alarms) == 1
    assert alarms[0]["condition"] == "table_drop"
    assert alarms[0]["drop_pct"] == 25.0


def test_table_drop_10pct_no_alarm():
    state = {"tables": {"mcp_servers": [{"checked_at": "x", "count": 100}]}, "sources": {}}
    conn = _conn_with_row_count(90)
    alarms, count = fc.check_table_drop(conn, "mcp_servers", state)
    assert count == 90
    assert alarms == []


def test_table_drop_no_history_no_alarm():
    state = {"tables": {}, "sources": {}}
    conn = _conn_with_row_count(5)
    alarms, count = fc.check_table_drop(conn, "mcp_servers", state)
    assert count == 5
    assert alarms == []


def test_dedupe_key_stable_across_reruns():
    """Title/route must not carry the day count or drop %, or a rerun
    would open a new bug instead of refreshing the same fingerprint."""
    alarm_today = {
        "condition": "source_stale", "table": "mcp_servers", "source": "x",
        "days": 14, "last_ingested_at": "2026-11-01T00:00:00Z",
    }
    alarm_later = {
        "condition": "source_stale", "table": "mcp_servers", "source": "x",
        "days": 40, "last_ingested_at": "2026-10-06T00:00:00Z",
    }
    assert fc.bug_payload(alarm_today)["title"] == fc.bug_payload(alarm_later)["title"]

    drop_today = {
        "condition": "table_drop", "table": "mcp_servers",
        "count": 75, "previous": 100, "drop_pct": 25.0,
    }
    drop_later = {
        "condition": "table_drop", "table": "mcp_servers",
        "count": 60, "previous": 100, "drop_pct": 40.0,
    }
    assert fc.bug_payload(drop_today)["title"] == fc.bug_payload(drop_later)["title"]


def test_bug_payload_satisfies_severity_b_context():
    alarm = {
        "condition": "source_stale", "table": "mcp_servers", "source": "x",
        "days": 14, "last_ingested_at": "2026-11-01T00:00:00Z",
    }
    payload = fc.bug_payload(alarm)
    assert payload["metadata"]["files"]
    assert payload["metadata"]["repro"]


def test_load_save_state_roundtrip(tmp_path):
    path = tmp_path / "freshness_state.json"
    state = fc.load_state(path)
    assert state == {"tables": {}, "sources": {}}
    state["tables"]["mcp_servers"] = [{"checked_at": "x", "count": 1}]
    fc.save_state(state, path)
    reloaded = fc.load_state(path)
    assert reloaded["tables"]["mcp_servers"] == [{"checked_at": "x", "count": 1}]
