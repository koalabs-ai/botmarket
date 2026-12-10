"""CLI: print the last N days of traffic_daily, plus the plan KPI line.

Deliberately not exposed over HTTP (simplest safe choice for data split by
UA class / route, even aggregate-only) — run this on the host instead:

    cd ~/botmarket-v3/backend && ../.venv/bin/python -m api.scripts.traffic_report --days 7

KPI (plan `proyecto-botmarket-20261114`): external callers/week = distinct
hashed clients with ua_class in (human, unknown) on route_kind in (mcp, api),
last 7 days. Computed as one COUNT(DISTINCT client_ip_hash) over the raw
access_log (not a sum of the daily rollup's per-group distinct_clients,
which would double-count a client seen under more than one ua_class/
route_kind on the same day).
"""

from __future__ import annotations

import argparse
import sqlite3

from api import access_log
from api.scripts import traffic_rollup

KPI_UA_CLASSES = ("human", "unknown")
KPI_ROUTE_KINDS = ("mcp", "api")
KPI_WINDOW_DAYS = 7


def _connect(db_path: str) -> sqlite3.Connection:
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    return db


def external_callers_per_week(db: sqlite3.Connection, as_of: str | None = None) -> int:
    ua_ph = ",".join("?" * len(KPI_UA_CLASSES))
    route_ph = ",".join("?" * len(KPI_ROUTE_KINDS))
    if as_of is None:
        row = db.execute(
            f"SELECT COUNT(DISTINCT client_ip_hash) FROM access_log "
            f"WHERE substr(ts, 1, 10) >= date('now', ?) AND client_ip_hash != '' "
            f"AND ua_class IN ({ua_ph}) AND route_kind IN ({route_ph})",
            (f"-{KPI_WINDOW_DAYS} days", *KPI_UA_CLASSES, *KPI_ROUTE_KINDS),
        ).fetchone()
    else:
        row = db.execute(
            f"SELECT COUNT(DISTINCT client_ip_hash) FROM access_log "
            f"WHERE substr(ts, 1, 10) >= date(?, ?) AND substr(ts, 1, 10) <= date(?) "
            f"AND client_ip_hash != '' "
            f"AND ua_class IN ({ua_ph}) AND route_kind IN ({route_ph})",
            (as_of, f"-{KPI_WINDOW_DAYS} days", as_of, *KPI_UA_CLASSES, *KPI_ROUTE_KINDS),
        ).fetchone()
    return int(row[0])


def print_report(db: sqlite3.Connection, days: int) -> None:
    rows = db.execute(
        "SELECT day, ua_class, route_kind, requests, distinct_clients, "
        "p50_ms, p95_ms, errors FROM traffic_daily "
        "WHERE day >= date('now', ?) ORDER BY day, ua_class, route_kind",
        (f"-{int(days)} days",),
    ).fetchall()
    print(f"{'day':10} {'ua_class':12} {'route':10} {'req':>6} {'clients':>8} {'p50':>6} {'p95':>6} {'err':>5}")
    for r in rows:
        print(
            f"{r['day']:10} {r['ua_class']:12} {r['route_kind']:10} "
            f"{r['requests']:>6} {r['distinct_clients']:>8} "
            f"{r['p50_ms']:>6} {r['p95_ms']:>6} {r['errors']:>5}"
        )
    kpi = external_callers_per_week(db)
    print(
        f"\nexternal callers/week (ua_class in human,unknown; route_kind in "
        f"mcp,api; last {KPI_WINDOW_DAYS}d): {kpi}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7, help="how many days of rows to print")
    parser.add_argument("--db", default=access_log.ACCESS_DB_PATH)
    args = parser.parse_args()
    db = _connect(args.db)
    try:
        access_log.ensure_schema(db)
        traffic_rollup.ensure_schema(db)
        print_report(db, args.days)
    finally:
        db.close()


if __name__ == "__main__":
    main()
