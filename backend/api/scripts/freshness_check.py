"""Freshness alarm for BotMarket's own catalog (item 0e41eef5).

Detects, from BotMarket's own data:

  (a) a source that has had no successful ingest for >=14 days
      (max `ingested_at`, per source, in each of the catalog tables);
  (b) a table whose row count fell >20% vs the previous run's snapshot.

Sources removed on purpose (``api.sources.REMOVED_SOURCES``) never alarm —
they are expected to be stale forever. Neither does any other "legacy"
source: one with no module that `run-ingest-daily.sh` / `run-ingest-
weekly.sh` actually invokes today (one-shot seeds, retired lists, closed
sources that predate the 2026-10-08 open-sources policy but were never
formally added to REMOVED_SOURCES). ``scheduled_source_labels()`` derives
the live set straight from the scripts and the ``api.scripts.ingest.*``
modules they call — never a hand-maintained list, so it can't drift from
what actually runs (item 0e41eef5 follow-up, lane B9: a stale check that
also fired on sources nothing refreshes any more was pure noise).

Per-source freshness is read straight from the DB's own `ingested_at`
column (ground truth, nothing to cache). Per-table row counts have no
history in the DB, so this script keeps its own append-only snapshot file
next to the catalog DB (``data/freshness_state.json``) and compares each
run's count against the previous one.

On alarm, files ONE bug per condition through koa-bugs' public intake
(``POST /v1/bugs`` — the same endpoint a human bug report hits, NOT
koa-bugs' internal ``FreshnessRegistry``, which only the koa-bugs daemon
itself can write to). The bug title/route never carry the day count or the
drop percentage, so a rerun refreshes the same bug (idempotent by
fingerprint) instead of opening a new one.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from api.sources import REMOVED_SOURCES, SOURCES

def _koa_url(service: str) -> str:
    """Base URL of a registry service. Resolver: scripts/koa_proxy_url.py in the koa root repo (koa#637; deliberately not copied here); hosts.toml active node, 24-nov-2026; KOA_*_URL env overrides win upstream."""
    try:
        import importlib.util as _u, os as _o
        _fs = [_o.path.join(_r, "scripts", "koa_proxy_url.py") for _r in (_o.environ.get("KOA_ROOT") or "", _o.path.expanduser("~/koa")) if _r]
        _f = next((_x for _x in _fs if _o.path.exists(_x)), _fs[-1])
        _s = _u.spec_from_file_location("koa_proxy_url", _f)
        _m = _u.module_from_spec(_s)
        _s.loader.exec_module(_m)
        return _m.service_url(service)
    except Exception as _e:  # resolver missing on this host: set the *_URL env var; boot does not fail
        import sys as _y
        print(f"WARNING: koa registry resolver unavailable ({_e}); set KOA_<SERVICE>_URL", file=_y.stderr)
        return ""


BACKEND_DIR = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get("BOTMARKET_DB", str(BACKEND_DIR / "data" / "botmarket.db")))
STATE_PATH = Path(os.environ.get("BOTMARKET_FRESHNESS_STATE", str(DB_PATH.parent / "freshness_state.json")))
BUGS_URL = (os.environ.get("KOA_BUGS_URL") or _koa_url("koa-bugs") + "/v1/bugs")

TABLES = ["mcp_servers", "agents", "skills", "tools", "x402_services"]
SOURCE_STALE_DAYS = 14
TABLE_DROP_RATIO = 0.20
REMOVED_LABELS = {s["label"] for s in REMOVED_SOURCES}

INGEST_DIR = Path(__file__).resolve().parent / "ingest"
SCHEDULE_SCRIPTS = (
    BACKEND_DIR / "scripts" / "run-ingest-daily.sh",
    BACKEND_DIR / "scripts" / "run-ingest-weekly.sh",
)


def _scheduled_module_names(scripts: Iterable[Path] = SCHEDULE_SCRIPTS) -> set[str]:
    """Module names under ``api.scripts.ingest`` that the given shell
    scripts actually invoke today. Handles a literal
    ``-m api.scripts.ingest.<mod>`` line, and a
    ``for x in $VAR; do ... -m "api.scripts.ingest.$x" ... done`` loop
    (resolved against ``VAR``'s own ``VAR="a b c"`` assignment in the same
    script, e.g. ``run-ingest-weekly.sh``'s ``SOURCES=``)."""
    names: set[str] = set()
    for path in scripts:
        text = path.read_text()
        names.update(re.findall(r'-m\s+"?api\.scripts\.ingest\.([A-Za-z0-9_]+)"?', text))
        for loop_var, list_var in re.findall(r"for\s+(\w+)\s+in\s+\$(\w+)\s*;?\s*do", text):
            if re.search(rf'-m\s+"api\.scripts\.ingest\.\${loop_var}"', text):
                m = re.search(rf'(?m)^{re.escape(list_var)}="([^"]*)"', text)
                if m:
                    names.update(m.group(1).split())
    return names


def _is_live_ingester(module_name: str) -> bool:
    """True if the module refreshes ``ingested_at`` via the shared
    ``base.run_scraper`` — as opposed to one-off maintenance on rows another
    ingester already owns (``pulsemcp_sunset`` only flips ``status``; it is
    scheduled but never refreshes anything, so it must stay legacy)."""
    try:
        text = (INGEST_DIR / f"{module_name}.py").read_text()
    except OSError:
        return False
    return "run_scraper(" in text


def _module_source_labels(module_name: str, known_labels: set[str]) -> set[str]:
    """Every ``source`` label this module can produce, read off its own
    public constants (``SOURCE_LABEL``/``SOURCE``, or a list/tuple/dict of
    them such as ``git_skills.REPOS`` or ``agents_a2a._SOURCES``), filtered
    to labels BotMarket actually knows about (``api.sources.SOURCES``)."""
    module = importlib.import_module(f"api.scripts.ingest.{module_name}")
    found: set[str] = set()

    def visit(value: Any) -> None:
        if isinstance(value, str):
            if value in known_labels:
                found.add(value)
        elif isinstance(value, dict):
            for v in value.values():
                visit(v)
        elif isinstance(value, (list, tuple, set)):
            for v in value:
                visit(v)

    for attr in vars(module).values():
        visit(attr)
    return found


def scheduled_source_labels() -> set[str]:
    """Source labels a module in ``run-ingest-daily.sh`` /
    ``run-ingest-weekly.sh`` actually refreshes today — the only ones the
    freshness alarm may fire on. Derived from the scripts and the modules
    themselves, never a hand-maintained list."""
    known_labels = set(SOURCES)
    labels: set[str] = set()
    for module_name in _scheduled_module_names():
        if _is_live_ingester(module_name):
            labels |= _module_source_labels(module_name, known_labels)
    return labels


def legacy_source_labels() -> list[str]:
    """Known labels no scheduled ingester refreshes any more — they never
    alarm; returned sorted so callers can print them once per run and keep
    them visible instead of silently muted."""
    return sorted(set(SOURCES) - REMOVED_LABELS - scheduled_source_labels())


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def load_state(path: Path = STATE_PATH) -> dict:
    try:
        with open(path) as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("tables", {})
    data.setdefault("sources", {})
    return data


def save_state(state: dict, path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def check_sources(
    conn: sqlite3.Connection, table: str, *, now: datetime,
    stale_days: int = SOURCE_STALE_DAYS, state: dict | None = None,
    scheduled_labels: set[str] | None = None,
) -> list[dict]:
    """Per-source staleness for `table`, straight from `ingested_at`.

    A source that never reported a timestamp never fires — same rule
    koa-bugs' own FreshnessRegistry uses: we cannot claim it fell if it
    never told us it was alive. Neither does a source nothing scheduled
    still refreshes (``scheduled_labels``, default `scheduled_source_labels()`
    — see module docstring): filing a bug for a one-shot seed or a retired
    list is noise, not a real incident.
    """
    if scheduled_labels is None:
        scheduled_labels = scheduled_source_labels()
    cols = _table_columns(conn, table)
    if not {"source", "ingested_at"} <= cols:
        return []
    alarms: list[dict] = []
    rows = conn.execute(
        f"SELECT source, MAX(ingested_at) FROM {table} "
        f"WHERE source IS NOT NULL AND source != '' GROUP BY source"
    ).fetchall()
    for source, max_ingested in rows:
        last_ok = _parse_ts(max_ingested)
        if state is not None:
            bucket = state["sources"].setdefault(table, {}).setdefault(source, [])
            bucket.append({
                "checked_at": now.isoformat(),
                "last_ingested_at": max_ingested,
                "days_stale": (now - last_ok).days if last_ok else None,
            })
        if source in REMOVED_LABELS:
            continue
        if source not in scheduled_labels:
            continue
        if last_ok is None:
            continue
        days = (now - last_ok).days
        if days < stale_days:
            continue
        alarms.append({
            "condition": "source_stale",
            "table": table,
            "source": source,
            "days": days,
            "last_ingested_at": max_ingested,
        })
    return alarms


def check_table_drop(
    conn: sqlite3.Connection, table: str, state: dict, *, drop_ratio: float = TABLE_DROP_RATIO,
) -> tuple[list[dict], int]:
    """Row-count drop for `table` vs the previous run's snapshot."""
    count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    history = state["tables"].setdefault(table, [])
    alarms: list[dict] = []
    if history:
        previous = history[-1]["count"]
        if previous > 0:
            drop = (previous - count) / previous
            if drop > drop_ratio:
                alarms.append({
                    "condition": "table_drop",
                    "table": table,
                    "count": count,
                    "previous": previous,
                    "drop_pct": round(drop * 100, 1),
                })
    return alarms, count


def bug_payload(alarm: dict) -> dict:
    """Bug body for one alarm. Title/route carry the key, never the
    day count or drop percentage — a rerun must refresh the same bug
    (fingerprint-stable), not open a new one."""
    if alarm["condition"] == "source_stale":
        clave = f"botmarket:{alarm['table']}:{alarm['source']}"
        title = f"[frescura] fuente {clave} caida"
        description = (
            f"La fuente '{alarm['source']}' en la tabla `{alarm['table']}` de BotMarket "
            f"lleva {alarm['days']} dias sin un ingest exitoso (ultimo ingested_at: "
            f"{alarm['last_ingested_at']}, umbral {SOURCE_STALE_DAYS}d)."
        )
    else:
        clave = f"botmarket:{alarm['table']}"
        title = f"[frescura] tabla {clave} bajo baseline"
        description = (
            f"La tabla `{alarm['table']}` de BotMarket tiene {alarm['count']} filas "
            f"contra {alarm['previous']} en el snapshot anterior — caida de "
            f"{alarm['drop_pct']}% (umbral {int(TABLE_DROP_RATIO * 100)}%)."
        )
    return {
        "title": title,
        "description_md": description,
        "severity": "B",
        "reporter": "botmarket-freshness-check",
        "tags": ["frescura", "botmarket", f"frescura:{alarm['condition']}"],
        "metadata": {
            "alarma": alarm,
            "files": ["11_work/koa/botmarket-v3/backend/api/scripts/freshness_check.py"],
            "repro": (
                "ssh <server> 'cd ~/botmarket-v3/backend && "
                "../.venv/bin/python -m api.scripts.freshness_check --dry-run'"
            ),
        },
    }


def file_bug(payload: dict, *, dry_run: bool) -> None:
    if dry_run:
        print(json.dumps(payload, ensure_ascii=False))
        return
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        BUGS_URL, data=body, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        print(f"freshness_check: failed to report to koa-bugs: {exc}", file=sys.stderr)


def run(
    *, db_path: Path = DB_PATH, state_path: Path = STATE_PATH, dry_run: bool = False,
    now: datetime | None = None,
) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    scheduled_labels = scheduled_source_labels()
    print(
        f"freshness_check: legacy sources (no scheduled ingester, never alarm): "
        f"{legacy_source_labels()}",
        file=sys.stderr,
    )
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        state = load_state(state_path)
        all_alarms: list[dict] = []
        for table in TABLES:
            all_alarms += check_sources(conn, table, now=now, state=state, scheduled_labels=scheduled_labels)
            drop_alarms, count = check_table_drop(conn, table, state)
            all_alarms += drop_alarms
            state["tables"].setdefault(table, []).append({
                "checked_at": now.isoformat(), "count": count,
            })
    finally:
        conn.close()
    save_state(state, state_path)
    for alarm in all_alarms:
        file_bug(bug_payload(alarm), dry_run=dry_run)
    return all_alarms


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print bug payloads instead of POSTing them")
    args = parser.parse_args()
    alarms = run(dry_run=args.dry_run)
    print(f"freshness_check: {len(alarms)} alarm(s)", file=sys.stderr)


if __name__ == "__main__":
    main()
