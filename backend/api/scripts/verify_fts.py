#!/usr/bin/env python3
"""verify_fts.py — FTS5 integrity + /v1/search, /v1/stats latency check.

Companion to migrate_v3_fts.py. Runs after every bulk import (or on demand) to
prove three things:

1. Each FTS virtual table has the same row count as its source table.
2. The FTS rebuild still produces matching counts after ``--force``.
3. ``/v1/search?q=postgres`` and ``/v1/stats`` respond under the 500ms budget
   on the current catalog volume.

Designed for both human operators (``python3 -m api.scripts.verify_fts``) and
the smoke harness (``scripts/smoke-botmarket.sh``). Exit code is 0 on PASS,
1 on any failure — so it can short-circuit a deploy.

Usage:
    python3 -m api.scripts.verify_fts                  # integrity check only
    python3 -m api.scripts.verify_fts --rebuild        # force rebuild first
    python3 -m api.scripts.verify_fts --check-latency  # also time the endpoints
    python3 -m api.scripts.verify_fts --budget-ms 250  # tighter latency budget
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from typing import Iterable

from fastapi.testclient import TestClient

from api.db import DB_PATH, get_db
from api.main import app
from api.rate_limit import limiter
from api.scripts.migrate_v3_fts import FTS_SPECS, install as fts_install


# (source_table, fts_table) — must match FTS_SPECS order, used to compare counts.
_PAIRS: list[tuple[str, str]] = [
    (source, fts) for fts, source, _, _ in FTS_SPECS
]

# Search probe queries — small set covers FTS, LIKE fallback, and bm25 ranking.
_SEARCH_PROBES: list[str] = ["postgres", "search", "ai"]


class Check:
    """Single named check + observed value + threshold + ok flag."""

    __slots__ = ("name", "value", "threshold", "ok")

    def __init__(self, name: str, value, threshold: str = "") -> None:
        self.name = name
        self.value = value
        self.threshold = threshold
        self.ok: bool = True


def _check_counts(db: sqlite3.Connection, *, rebuild: bool, silent: bool = False) -> list[Check]:
    """Run install() (idempotent) or install(force=True), then compare counts."""
    t0 = time.perf_counter()
    if silent:
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            fts_install(force=rebuild)
    else:
        fts_install(force=rebuild)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    checks: list[Check] = [
        Check("fts_rebuild_ms", f"{elapsed_ms:.1f}", threshold="<2000"),
    ]
    if elapsed_ms >= 2000:
        checks[-1].ok = False

    for source, fts in _PAIRS:
        src_n = db.execute(f"SELECT COUNT(*) FROM {source}").fetchone()[0]
        fts_n = db.execute(f"SELECT COUNT(*) FROM {fts}").fetchone()[0]
        c = Check(f"{source}→{fts}", f"src={src_n} fts={fts_n}", threshold="equal")
        c.ok = src_n == fts_n
        checks.append(c)

    # T-5.1: mcp_servers_fts / agents_fts must index the tags column.
    for fts in ("mcp_servers_fts", "agents_fts"):
        cols = {r[1] for r in db.execute(f"PRAGMA table_info({fts})")}
        c = Check(f"{fts} has tags column", "yes" if "tags" in cols else "no", threshold="yes")
        c.ok = "tags" in cols
        checks.append(c)
    return checks


def _probe_latency(
    client: TestClient,
    *,
    budget_ms: float,
) -> list[Check]:
    """Time /v1/search?q=X (3 probes) and /v1/stats via the FastAPI TestClient.

    Uses the in-process app — no network — so the timing isolates DB + bm25
    cost from any Caddy/HTTP overhead. Real prod numbers will include that
    overhead but at our sizes it stays well under the budget.
    """
    limiter.enabled = False
    try:
        checks: list[Check] = []
        for q in _SEARCH_PROBES:
            t0 = time.perf_counter()
            r = client.get("/v1/search", params={"q": q, "limit": 20})
            elapsed = (time.perf_counter() - t0) * 1000.0
            ok = r.status_code == 200 and elapsed < budget_ms
            try:
                payload = r.json()
            except Exception:
                payload = {}
            total = sum(len(v) for k, v in payload.items() if isinstance(v, list))
            c = Check(
                f"GET /v1/search?q={q}",
                f"{elapsed:.1f}ms hits={total}",
                threshold=f"<{budget_ms:.0f}",
            )
            c.ok = ok
            checks.append(c)

        t0 = time.perf_counter()
        r = client.get("/v1/stats")
        elapsed = (time.perf_counter() - t0) * 1000.0
        ok = r.status_code == 200 and elapsed < budget_ms
        c = Check(
            "GET /v1/stats",
            f"{elapsed:.1f}ms",
            threshold=f"<{budget_ms:.0f}",
        )
        c.ok = ok
        checks.append(c)
        return checks
    finally:
        limiter.enabled = True


def _render_report(checks: Iterable[Check]) -> tuple[str, bool]:
    """Format PASS/FAIL table. Returns (text, all_ok)."""
    rows = list(checks)
    name_w = max(len(c.name) for c in rows) if rows else 0
    value_w = max(len(c.value) for c in rows) if rows else 0
    all_ok = all(c.ok for c in rows)
    verdict = "PASS" if all_ok else "FAIL"
    lines = [f"verify_fts  {verdict}  ({len(rows)} checks)"]
    for c in rows:
        flag = "ok" if c.ok else "FAIL"
        lines.append(
            f"  [{flag:4}] {c.name.ljust(name_w)}  {c.value.ljust(value_w)}  {c.threshold}"
        )
    return "\n".join(lines), all_ok


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--rebuild", action="store_true",
                   help="drop + recreate the FTS tables before the integrity check")
    p.add_argument("--check-latency", action="store_true",
                   help="also time /v1/search and /v1/stats via in-process TestClient")
    p.add_argument("--budget-ms", type=float, default=500.0,
                   help="latency budget per probe (default 500)")
    p.add_argument("--json", action="store_true",
                   help="machine-readable JSON output")
    p.add_argument("--db", default=DB_PATH,
                   help=f"DB path (default {DB_PATH})")
    args = p.parse_args(argv)

    db = sqlite3.connect(args.db)
    try:
        checks = _check_counts(db, rebuild=args.rebuild, silent=args.json)
    finally:
        db.close()

    if args.check_latency:
        # Re-open against the same DB so TestClient sees it.
        # Monkey-patch api.db.DB_PATH for the duration of the probes.
        import api.db
        prev = api.db.DB_PATH
        api.db.DB_PATH = args.db
        try:
            client = TestClient(app)
            checks.extend(_probe_latency(client, budget_ms=args.budget_ms))
        finally:
            api.db.DB_PATH = prev

    if args.json:
        print(json.dumps(
            [{"name": c.name, "value": c.value, "threshold": c.threshold, "ok": c.ok}
             for c in checks],
            indent=2,
        ))
    else:
        text, ok = _render_report(checks)
        print(text)

    return 0 if all(c.ok for c in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
