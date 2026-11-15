"""Tests for api/access_log.py — BotMarket's own, separate access log."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from api import access_log


@pytest.fixture()
def access_db_path(tmp_path, monkeypatch):
    path = tmp_path / "access.db"
    monkeypatch.setattr(access_log, "ACCESS_DB_PATH", str(path))
    access_log.reset_salt_cache()
    access_log.writer.dropped = 0
    access_log.writer.write_errors = 0
    yield path
    access_log.reset_salt_cache()


def test_classify_ua_koa_internal():
    assert access_log.classify_ua("koa-internal/health-probe") == "koa-internal"


def test_classify_ua_bot():
    assert access_log.classify_ua("Mozilla/5.0 (compatible; Googlebot/2.1)") == "bot"
    assert access_log.classify_ua("python-requests/2.31") == "bot"


def test_classify_ua_human():
    assert access_log.classify_ua(
        "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
    ) == "human"


def test_classify_ua_unknown():
    assert access_log.classify_ua("") == "unknown"
    assert access_log.classify_ua("some-custom-client/1.0") == "unknown"


def test_route_kind():
    assert access_log.route_kind("/mcp/tools") == "mcp"
    assert access_log.route_kind("/.well-known/ai-plugin.json") == "well-known"
    assert access_log.route_kind("/llms.txt") == "well-known"
    assert access_log.route_kind("/v1/mcps") == "api"
    assert access_log.route_kind("/payments") == "other"


def test_sanitize_path_strips_query_values():
    out = access_log.sanitize_path("/v1/mcps", "q=secret-term&category=db")
    assert out == "/v1/mcps?category,q"
    assert "secret-term" not in out
    assert "db" not in out


def test_sanitize_path_no_query():
    assert access_log.sanitize_path("/v1/stats", "") == "/v1/stats"


def test_hash_ip_never_raw_and_deterministic(access_db_path):
    salt = access_log._get_salt()
    h1 = access_log.hash_ip("203.0.113.5", salt)
    h2 = access_log.hash_ip("203.0.113.5", salt)
    assert h1 == h2
    assert "203.0.113.5" not in h1
    assert len(h1) == 64  # sha256 hexdigest


def test_hash_ip_rotates_by_day(access_db_path):
    salt = access_log._get_salt()
    day1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    day2 = datetime(2026, 1, 2, tzinfo=timezone.utc)
    h1 = access_log.hash_ip("203.0.113.5", salt, when=day1)
    h2 = access_log.hash_ip("203.0.113.5", salt, when=day2)
    assert h1 != h2


def test_salt_file_created_mode_600(access_db_path):
    access_log._get_salt()
    salt_path = access_log._salt_path()
    assert salt_path.exists()
    mode = salt_path.stat().st_mode & 0o777
    assert mode == 0o600


def test_enqueue_and_flush_writes_row(access_db_path):
    row = (
        datetime.now(timezone.utc).isoformat(), "GET", "/v1/stats", 200, 5,
        "human", "Mozilla/5.0", "deadbeef", "api",
    )
    access_log.writer.enqueue(row)
    n = access_log.writer.flush()
    assert n == 1
    db = sqlite3.connect(access_db_path)
    try:
        got = db.execute("SELECT method, path, status, ua_class, route_kind FROM access_log").fetchone()
    finally:
        db.close()
    assert got == ("GET", "/v1/stats", 200, "human", "api")


def test_flush_survives_db_error(access_db_path, monkeypatch):
    def boom():
        raise OSError("disk is on fire")

    monkeypatch.setattr(access_log, "get_access_db", boom)
    access_log.writer.enqueue(("ts", "GET", "/x", 200, 1, "unknown", "", "h", "other"))
    before = access_log.writer.write_errors
    n = access_log.writer.flush()  # must not raise
    assert n == 1
    assert access_log.writer.write_errors == before + 1


def test_enqueue_drops_when_full(access_db_path):
    access_log.writer._maxsize = 2
    try:
        for i in range(5):
            access_log.writer.enqueue(("ts", "GET", f"/{i}", 200, 1, "unknown", "", "h", "other"))
        assert access_log.writer.dropped >= 3
    finally:
        access_log.writer._maxsize = access_log.QUEUE_MAXSIZE
        access_log.writer.flush()


def test_prune_old_drops_rows_past_retention(access_db_path):
    db = access_log.get_access_db()
    try:
        access_log.ensure_schema(db)
        now = datetime.now(timezone.utc)
        old_ts = (now - timedelta(days=40)).isoformat()
        recent_ts = (now - timedelta(days=5)).isoformat()
        db.execute(
            access_log.INSERT_SQL,
            (old_ts, "GET", "/old", 200, 1, "human", "", "h1", "api"),
        )
        db.execute(
            access_log.INSERT_SQL,
            (recent_ts, "GET", "/recent", 200, 1, "human", "", "h2", "api"),
        )
        db.commit()
        deleted = access_log.prune_old(db, now=now)
        assert deleted == 1
        rows = [r["path"] for r in db.execute("SELECT path FROM access_log").fetchall()]
        assert rows == ["/recent"]
    finally:
        db.close()


def test_middleware_logs_a_real_request(access_db_path, client):
    # `client` (conftest.py) seeds a real temp botmarket DB and runs app
    # startup; `access_db_path` (this file) points ACCESS_DB_PATH elsewhere.
    resp = client.get("/v1/stats", headers={"User-Agent": "koa-internal/test-probe"})
    assert resp.status_code == 200

    access_log.writer.flush()
    db = sqlite3.connect(access_db_path)
    try:
        row = db.execute(
            "SELECT method, path, status, ua_class, route_kind, client_ip_hash "
            "FROM access_log WHERE path = '/v1/stats'"
        ).fetchone()
    finally:
        db.close()
    assert row is not None
    method, path, status, ua_class, route_kind, ip_hash = row
    assert method == "GET"
    assert status == 200
    assert ua_class == "koa-internal"
    assert route_kind == "api"
    assert ip_hash and ip_hash != "testclient"
