#!/usr/bin/env python3
"""health_probe.py — probe every registered agent's /health endpoint.

Reads agents with a non-null `url` from the SQLite catalog, stalest
first, GETs `<url>/health` for each (5s timeout, one retry on network
errors, concurrency cap 32) and, when that answers non-2xx, the A2A card
at `<url>/.well-known/agent-card.json` — an A2A agent is not required to
serve /health. Results are written back to `agents.health_ok /
health_latency_ms / health_checked_at` as they arrive.

The run stops launching probes after `--budget` seconds (default 240,
under the unit's TimeoutStartSec=300). With ~3.9k agents, mostly down,
a full pass no longer fits in one run; the old code wrote only at the
end, so every run was killed and nothing was saved from 2026-09-20 to
2026-10-08. Stalest-first + incremental writes means each run advances
the rotation. Every probe is also appended to
`agent_health_history` (created idempotently here) to power future
trend UI.

A crashed probe on one agent never aborts the run — per-agent
try/except, failures counted in the summary.

Cadence (api/health.py): an agent that failed DEAD_AFTER probes in a row
(about a week) is probed once a day instead of every hour; one answer
puts it back on the hourly rotation. `--all` ignores that for one run.
`--backfill-failures` fills agents.consecutive_failures from the history
table once (needed after the first deploy of this, 2026-11-07).

Usage:
    python3 -m api.scripts.health_probe                 # probe all, write
    python3 -m api.scripts.health_probe --dry-run       # probe, don't write
    python3 -m api.scripts.health_probe --limit 5 --verbose
    python3 -m api.scripts.health_probe --all              # ignore the daily rotation
    python3 -m api.scripts.health_probe --backfill-failures  # one-off, then exit

Exit codes: 0 always (even with agents down), 2 if the DB is unreachable.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import httpx

from api.netguard import PublicOnlyTransport

# Allow running as a script (python3 path/to/script.py) or as a module
# (python3 -m api.scripts.health_probe). The latter is preferred because
# it picks up the package's relative DB path.
try:
    from api import health
    from api.db import get_db
except ImportError:
    HERE = Path(__file__).resolve()
    sys.path.insert(0, str(HERE.parents[2]))
    from api import health  # type: ignore
    from api.db import get_db  # type: ignore

TIMEOUT_S = 5.0
CONCURRENCY = 32
RETRIES = 1  # extra attempts after the first (network errors only)
BUDGET_S = 240.0
CARD_PATH = "/.well-known/agent-card.json"

HISTORY_DDL = """
CREATE TABLE IF NOT EXISTS agent_health_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_slug TEXT NOT NULL,
    ok INTEGER NOT NULL,
    latency_ms INTEGER,
    checked_at TEXT NOT NULL
)
"""


def utc_now() -> str:
    """UTC timestamp as ISO-8601 with Z suffix (string-comparable, matches
    the format already present in agents.health_checked_at seed data)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def backfill_failures(db) -> int:
    """Set agents.consecutive_failures to the number of failed probes since
    the agent's last success in agent_health_history. One pass over the
    history, ordered, so it costs one scan instead of one per agent."""
    trailing: dict[str, int] = {}
    for slug, ok in db.execute(
        "SELECT agent_slug, ok FROM agent_health_history ORDER BY agent_slug, checked_at, id"
    ):
        trailing[slug] = 0 if ok else trailing.get(slug, 0) + 1
    db.executemany(
        "UPDATE agents SET consecutive_failures=? WHERE slug=?",
        [(n, slug) for slug, n in trailing.items()],
    )
    db.commit()
    return sum(1 for n in trailing.values() if n >= health.DEAD_AFTER)


def select_agents(db, probe_all_agents: bool = False) -> tuple[list[tuple[str, str]], int]:
    """Agents to probe now, stalest first, and how many were left for later
    because they are on the daily rotation."""
    base = "SELECT slug, url FROM agents WHERE url IS NOT NULL AND url != ''"
    order = " ORDER BY COALESCE(health_checked_at, '') ASC, slug"
    total = db.execute(f"SELECT COUNT(*) FROM ({base})").fetchone()[0]
    if probe_all_agents:
        rows = db.execute(base + order).fetchall()
    else:
        rows = db.execute(f"{base} AND {health.due_condition()}{order}",
                          (health.dead_cutoff(),)).fetchall()
    return [(r[0], r[1]) for r in rows], total - len(rows)


def health_url(base: str) -> str:
    return base.rstrip("/") + "/health"


def card_url(base: str) -> str:
    return base.rstrip("/") + CARD_PATH


async def _get_ok(client: httpx.AsyncClient, target: str) -> tuple[int, int]:
    """GET with a hard wall-clock cap (httpx timeouts are per-phase, so a
    server dripping bytes could otherwise hold a slot). Returns (ok, ms)."""
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    resp = await asyncio.wait_for(client.get(target), TIMEOUT_S * 2)
    latency_ms = int((loop.time() - t0) * 1000)
    return (1 if 200 <= resp.status_code < 300 else 0), latency_ms


async def probe_one(
    client: httpx.AsyncClient, sem: asyncio.Semaphore, slug: str, url: str,
    deadline: float | None = None,
) -> tuple[str, int, int | None, str | None] | None:
    """Probe one agent. Returns (slug, ok, latency_ms, error), or None when
    the slot opened after ``deadline`` (loop time). Never raises."""
    attempts = 1 + RETRIES
    last_err: str | None = None
    async with sem:
        if deadline is not None and asyncio.get_running_loop().time() >= deadline:
            return None
        for attempt in range(attempts):
            try:
                ok, latency_ms = await _get_ok(client, health_url(url))
                if ok:
                    return slug, 1, latency_ms, None
                # Reachable but no /health: an A2A card counts as alive.
                try:
                    ok, card_ms = await _get_ok(client, card_url(url))
                except Exception:  # noqa: BLE001
                    ok = 0
                if ok:
                    return slug, 1, card_ms, None
                return slug, 0, latency_ms, "no /health and no agent card"
            except Exception as exc:  # timeout, DNS, TLS, conn refused…
                last_err = f"{type(exc).__name__}: {exc}"
                if attempt < attempts - 1:
                    await asyncio.sleep(0.5)
        return slug, 0, None, last_err


async def probe_all(
    agents: list[tuple[str, str]],
    verbose: bool,
    on_result: Callable[[tuple[str, int, int | None, str | None]], None],
    budget_s: float = BUDGET_S,
) -> list[tuple[str, int, int | None, str | None]]:
    """Probe in order, handing each result to ``on_result`` as it lands.
    Stops starting new probes once ``budget_s`` has elapsed; in-flight
    ones finish (each is capped at ~2*TIMEOUT_S per attempt)."""
    sem = asyncio.Semaphore(CONCURRENCY)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget_s
    results: list[tuple[str, int, int | None, str | None]] = []

    async def guarded(slug: str, url: str) -> None:
        res = await probe_one(client, sem, slug, url, deadline)
        if res is not None:
            results.append(res)
            on_result(res)

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(TIMEOUT_S), follow_redirects=True,
        transport=PublicOnlyTransport(),
    ) as client:
        await asyncio.gather(*(guarded(slug, url) for slug, url in agents))
    if verbose:
        for slug, ok, latency_ms, err in results:
            state = "ok" if ok else "DOWN"
            lat = f"{latency_ms}ms" if latency_ms is not None else "-"
            note = f" ({err})" if err and not ok else ""
            print(f"  [{state:4}] {slug:40} {lat:>8}{note}")
    return results


def run() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="probe but don't write")
    parser.add_argument("--limit", type=int, default=0, help="probe at most N agents")
    parser.add_argument("--verbose", action="store_true", help="per-agent output")
    parser.add_argument("--budget", type=float, default=BUDGET_S,
                        help="stop starting probes after N seconds")
    parser.add_argument("--all", action="store_true",
                        help="probe long-dead agents too (ignore the daily rotation)")
    parser.add_argument("--backfill-failures", action="store_true",
                        help="fill agents.consecutive_failures from the history, then exit")
    args = parser.parse_args()

    try:
        db = get_db()
        db.execute("SELECT 1")
    except Exception as exc:
        print(f"error: DB unreachable: {exc}", file=sys.stderr)
        return 2

    try:
        db.execute(HISTORY_DDL)
        health.ensure_schema(db)
        if args.backfill_failures:
            dead = backfill_failures(db)
            print(f"backfilled consecutive_failures; {dead} agents now on the daily rotation")
            return 0
        # Stalest first (never-checked rows sort first), so a run cut short
        # by --budget still advances the rotation.
        agents, deferred = select_agents(db, args.all)
        if args.limit > 0:
            agents = agents[: args.limit]

        def write(res: tuple[str, int, int | None, str | None]) -> None:
            if args.dry_run:
                return
            slug, ok, latency_ms, _err = res
            checked_at = utc_now()
            db.execute(
                "UPDATE agents SET health_ok=?, health_latency_ms=?, health_checked_at=?, "
                "consecutive_failures=CASE WHEN ? THEN 0 ELSE COALESCE(consecutive_failures, 0) + 1 END "
                "WHERE slug=?",
                (ok, latency_ms, checked_at, ok, slug),
            )
            db.execute(
                "INSERT INTO agent_health_history"
                "(agent_slug, ok, latency_ms, checked_at) VALUES(?,?,?,?)",
                (slug, ok, latency_ms, checked_at),
            )
            # Commit per result: results trickle in over minutes, and an
            # open write transaction would lock out the API and the ingest
            # timers ("database is locked", 2026-10-08).
            db.commit()

        try:
            results = asyncio.run(
                probe_all(agents, args.verbose, write, args.budget)
            )
        finally:
            if not args.dry_run:
                db.commit()

        probed = len(results)
        ok_n = sum(1 for _s, ok, _l, _e in results if ok)
        down_n = probed - ok_n
        lats = [l for _s, _ok, l, _e in results if l is not None]
        avg_ms = int(sum(lats) / len(lats)) if lats else 0
        suffix = " (dry-run, nothing written)" if args.dry_run else ""
        print(f"probed={probed}/{len(agents)} ok={ok_n} down={down_n} "
              f"avg_ms={avg_ms} daily_rotation_skipped={deferred}{suffix}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(run())
