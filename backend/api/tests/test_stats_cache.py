"""Cache behavior of /v1/stats (item 9d6fd922: counts shouldn't re-scan the
full catalog on every call — see api/main.py's _stats_cache comment).
"""

from __future__ import annotations

import os
import sqlite3
import time
import types

import api.db
import api.main as main


def test_stats_cache_serves_repeat_calls_without_recompute(client, monkeypatch):
    first = client.get("/v1/stats").json()

    calls = {"n": 0}
    real_compute = main._compute_stats

    def counting_compute(db):
        calls["n"] += 1
        return real_compute(db)

    monkeypatch.setattr(main, "_compute_stats", counting_compute)

    second = client.get("/v1/stats").json()
    assert second == first
    assert calls["n"] == 0  # served from cache, never recomputed


def test_stats_cache_invalidates_after_a_write(client):
    before = client.get("/v1/stats").json()

    conn = sqlite3.connect(api.db.DB_PATH)
    try:
        conn.execute(
            "INSERT INTO mcp_servers(name, slug, description, category, stars, status, listed)"
            " VALUES (?,?,?,?,?,?,1)",
            ("New MCP", "new-mcp-cache-test", "fresh row", "general", 1, "active"),
        )
        conn.commit()
    finally:
        conn.close()

    after = client.get("/v1/stats").json()
    assert after["mcps"] == before["mcps"] + 1
    assert after["mcps_indexed"] == before["mcps_indexed"] + 1


def test_stats_cache_ttl_forces_refresh_without_a_checkpoint(client, monkeypatch):
    """Under concurrent connections, WAL may not checkpoint on a writer's close, so the main
    DB file's mtime can stay put even after a real write. The TTL is the backstop for that case:
    simulate "mtime never moves" and show the cache still refreshes once the TTL elapses."""
    first = client.get("/v1/stats").json()

    frozen_mtime = os.stat(api.db.DB_PATH).st_mtime_ns
    monkeypatch.setattr(os, "stat", lambda *a, **k: types.SimpleNamespace(st_mtime_ns=frozen_mtime))

    calls = {"n": 0}
    real_compute = main._compute_stats

    def counting_compute(db):
        calls["n"] += 1
        return real_compute(db)

    monkeypatch.setattr(main, "_compute_stats", counting_compute)

    clock = {"t": time.monotonic()}
    monkeypatch.setattr(time, "monotonic", lambda: clock["t"])

    still_cached = client.get("/v1/stats").json()
    assert still_cached == first
    assert calls["n"] == 0  # mtime unchanged, within TTL: still served from cache

    clock["t"] += main._STATS_CACHE_TTL_S + 0.01
    refreshed = client.get("/v1/stats").json()
    assert refreshed == first
    assert calls["n"] == 1  # TTL elapsed despite mtime never moving: forced a recompute


def test_stats_cache_keyed_by_db_path(client, tmp_path, monkeypatch):
    """Two different DB files must not share a cached value (bdea-style
    collision guard: different sqlite files can share the same mtime second,
    so a path-less cache key would leak one db's counts into another's)."""
    first = client.get("/v1/stats").json()

    other_path = tmp_path / "other.db"
    conn = sqlite3.connect(other_path)
    try:
        conn.executescript(
            "CREATE TABLE agents(id INTEGER PRIMARY KEY, status TEXT);"
            "CREATE TABLE mcp_servers(id INTEGER PRIMARY KEY, status TEXT, listed INTEGER,"
            " install_kind TEXT);"
            "CREATE TABLE tools(id INTEGER PRIMARY KEY, status TEXT);"
            "CREATE TABLE frameworks(id INTEGER PRIMARY KEY);"
            "CREATE TABLE protocols(id INTEGER PRIMARY KEY);"
            "CREATE TABLE skills(id INTEGER PRIMARY KEY, listed INTEGER);"
            "CREATE TABLE x402_services(id INTEGER PRIMARY KEY, status TEXT);"
        )
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setattr(api.db, "DB_PATH", str(other_path))
    other = client.get("/v1/stats").json()
    assert other["mcps"] == 0
    assert other != first


def test_search_cache_serves_repeat_calls_and_invalidates_after_write(client):
    first = client.get("/v1/search", params={"q": "postgres"}).json()
    assert client.get("/v1/search", params={"q": "postgres"}).json() == first
    assert main._search_cache  # populated

    conn = sqlite3.connect(api.db.DB_PATH)
    try:
        conn.execute(
            "INSERT INTO mcp_servers(name, slug, description, category, stars, status, listed)"
            " VALUES (?,?,?,?,?,?,1)",
            ("Zzcachetest postgres", "zzcachetest-postgres", "postgres cache probe", "general", 9999, "active"),
        )
        conn.commit()
    finally:
        conn.close()

    after = client.get("/v1/search", params={"q": "postgres"}).json()
    assert any(m["slug"] == "zzcachetest-postgres" for m in after["mcps"])
