"""Health-probe cadence, shared by the probe (scripts/health_probe.py) and the
API's /v1/health/summary, so both agree on when a check is fresh.

Most registered agents never answer: on 2026-11-07, 5,785 of 6,807 had not
answered once in 30 days of history, and 2,882 of the down ones point at a
GitHub repo page, not a service. Probing all of them every hour cost ~86 s of
CPU per run and ~69k requests a day to github.com. Nobody is retired: an agent
down for DEAD_AFTER consecutive probes (about a week at one probe an hour) is
probed once every DEAD_INTERVAL_H instead of hourly, and one answer puts it
back on the hourly rotation.

`agents.consecutive_failures` carries the count: 0 after any answer, +1 per
failed probe. `health_probe.py --backfill-failures` fills it once from
`agent_health_history`.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

DEAD_AFTER = 168          # consecutive failed probes before an agent moves to the daily rotation
DEAD_INTERVAL_H = 24      # how often a long-dead agent is still probed
FRESH_H = 2               # hourly timer + up to 5 min random delay + a ~4 min run, with room
DEAD_FRESH_H = DEAD_INTERVAL_H + 2

# An agent on the slow (daily) rotation.
LONG_DEAD = f"(health_ok = 0 AND COALESCE(consecutive_failures, 0) >= {DEAD_AFTER})"


def ensure_schema(db) -> None:
    """agents.consecutive_failures exists in the production database but no
    schema in the repo declares it. Idempotent; safe at every API start."""
    have = {r[1] for r in db.execute("PRAGMA table_info(agents)")}
    if have and "consecutive_failures" not in have:
        db.execute("ALTER TABLE agents ADD COLUMN consecutive_failures INTEGER DEFAULT 0")
        db.commit()


def iso(dt: datetime) -> str:
    """UTC ISO-8601 with a Z suffix: string-comparable with health_checked_at."""
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def due_condition() -> str:
    """SQL condition (one `?` = dead cutoff) for agents the probe should check now."""
    return f"(health_checked_at IS NULL OR NOT {LONG_DEAD} OR health_checked_at < ?)"


def dead_cutoff(now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return iso(now - timedelta(hours=DEAD_INTERVAL_H) + timedelta(minutes=10))


def stale_condition() -> str:
    """SQL condition (`?` = fresh cutoff, `?` = dead-fresh cutoff) for a check
    too old to count as up/down, given the agent's rotation."""
    return (f"(health_checked_at IS NULL OR "
            f"(CASE WHEN {LONG_DEAD} THEN health_checked_at < ? ELSE health_checked_at < ? END))")


def stale_params(now: datetime | None = None) -> tuple[str, str]:
    now = now or datetime.now(timezone.utc)
    return iso(now - timedelta(hours=DEAD_FRESH_H)), iso(now - timedelta(hours=FRESH_H))
