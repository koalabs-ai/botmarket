"""Daily traffic rollup — aggregates access_log into traffic_daily.

Lives in the same SQLite file as access_log (BOTMARKET_ACCESS_DB), not
botmarket.db. Runs from the same startup hook that prunes access_log (see
main.py `_run_startup_migrations`) — no separate systemd unit. Each call
fully recomputes the requested days from the raw access_log rows and
upserts, so running it twice (or on every app restart) is idempotent.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

DEFAULT_RECENT_DAYS = 2  # yesterday + today


def ensure_schema(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS traffic_daily("
        "day TEXT NOT NULL, "
        "ua_class TEXT NOT NULL, "
        "route_kind TEXT NOT NULL, "
        "requests INTEGER NOT NULL DEFAULT 0, "
        "distinct_clients INTEGER NOT NULL DEFAULT 0, "
        "p50_ms INTEGER NOT NULL DEFAULT 0, "
        "p95_ms INTEGER NOT NULL DEFAULT 0, "
        "errors INTEGER NOT NULL DEFAULT 0, "
        "PRIMARY KEY (day, ua_class, route_kind)"
        ")"
    )
    db.commit()


def _percentile(values: list, pct: float) -> int:
    if not values:
        return 0
    s = sorted(values)
    idx = min(len(s) - 1, int(round(pct * (len(s) - 1))))
    return int(s[idx])


def rollup_day(db: sqlite3.Connection, day: str) -> int:
    """(Re)compute the rollup for one UTC day (YYYY-MM-DD). Returns group count."""
    rows = db.execute(
        "SELECT ua_class, route_kind, status, duration_ms, client_ip_hash "
        "FROM access_log WHERE ts >= ? AND ts < ?",
        (f"{day}T00:00:00", f"{day}T23:59:59.999999"),
    ).fetchall()
    groups: dict = {}
    for r in rows:
        key = (r["ua_class"], r["route_kind"])
        g = groups.setdefault(key, {"durations": [], "clients": set(), "errors": 0})
        g["durations"].append(int(r["duration_ms"] or 0))
        if r["client_ip_hash"]:
            g["clients"].add(r["client_ip_hash"])
        if int(r["status"] or 0) >= 500:
            g["errors"] += 1
    for (ua_class, kind), g in groups.items():
        db.execute(
            "INSERT INTO traffic_daily(day, ua_class, route_kind, requests, "
            "distinct_clients, p50_ms, p95_ms, errors) VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(day, ua_class, route_kind) DO UPDATE SET "
            "requests=excluded.requests, distinct_clients=excluded.distinct_clients, "
            "p50_ms=excluded.p50_ms, p95_ms=excluded.p95_ms, errors=excluded.errors",
            (
                day,
                ua_class,
                kind,
                len(g["durations"]),
                len(g["clients"]),
                _percentile(g["durations"], 0.50),
                _percentile(g["durations"], 0.95),
                g["errors"],
            ),
        )
    # Drop any group that previously had rows for this day but no longer does
    # (e.g. access_log for that day was pruned) so a recompute never leaves
    # stale counts behind — keeps rollup_day idempotent against source changes.
    if groups:
        placeholders = ",".join("(?,?)" for _ in groups)
        params = [v for pair in groups for v in pair]
        db.execute(
            f"DELETE FROM traffic_daily WHERE day=? AND "
            f"(ua_class, route_kind) NOT IN (VALUES {placeholders})",
            [day, *params],
        )
    else:
        db.execute("DELETE FROM traffic_daily WHERE day=?", (day,))
    db.commit()
    return len(groups)


def rollup_recent(db: sqlite3.Connection, days: int = DEFAULT_RECENT_DAYS, now=None) -> None:
    """Idempotent upsert for the last `days` days (default: yesterday + today)."""
    now = now or datetime.now(timezone.utc)
    for offset in range(days):
        day = (now - timedelta(days=offset)).strftime("%Y-%m-%d")
        rollup_day(db, day)
