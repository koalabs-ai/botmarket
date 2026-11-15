#!/usr/bin/env python3
"""rebuild_catalog.py — full open-sources catalog rebuild (2026-10-08).

Context: BotMarket moved to an "open sources only" policy (glama.ai,
smithery, skillsmp, aiagentsdirectory, apify removed — see
``api.sources.REMOVED_SOURCES``) and added two independent-discovery
sources (github_repos, npm_mcp). This script rebuilds the catalog from
every OPEN scraper so the removed sources' rows are gone and the new
sources' rows are in, without ever leaving the live site with a hole.

Five steps:

1. ``--copy-prod``      copy the prod DB file to a staging DB.
2. ``--run-scrapers``   in staging, DELETE every catalog row this rebuild
                        can regenerate (anything NOT in
                        NO_SCRAPER_PRESERVE_LABELS and not a manual/
                        hand-curated row — see that set's docstring), then
                        run every open scraper's full crawl against staging.
3. (automatic, always) preserve public slugs: before the DELETE in step 2,
   every row's (canonical_key -> slug) is snapshotted; after the scrapers
   run, any row whose canonical_key matches an old snapshot entry but whose
   slug drifted (typically: the entity used to be found only via a closed
   source, under that source's slug prefix, and is now found via a
   different open source) gets renamed back to its old public slug.
4. ``--report``         print a before/after count-by-source table per
                        table, how many ex-removed-source canonical_keys
                        are now covered by an open source (pure
                        measurement), and which tables would fail the
                        "new count >= 50% of old (minus removed sources)"
                        sanity gate.
5. ``--swap``           with a verified backup already in hand, replace
                        prod's catalog tables with staging's, ONE TABLE AT
                        A TIME in its own transaction (so prod never has a
                        half-rebuilt table visible, and a table that fails
                        the 50% gate is skipped — the site keeps serving
                        its current rows for that table instead of a
                        hole), then runs api.scripts.migrate_v3_fts so
                        /v1/search sees the result.

Usage (typical full run):
    python3 -m api.scripts.rebuild_catalog \\
        --prod-db /opt/botmarket/backend/data/botmarket.db \\
        --staging-db /tmp/botmarket-staging.db \\
        --copy-prod --run-scrapers --report

    # ... inspect the report, confirm the backup exists, then:
    python3 -m api.scripts.rebuild_catalog \\
        --prod-db /opt/botmarket/backend/data/botmarket.db \\
        --staging-db /tmp/botmarket-staging.db \\
        --swap --report

A full crawl can run on a different machine than prod (github_repos'
bisected full crawl is request-heavy) — copy the resulting staging DB file
to prod's host before ``--swap``.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
BACKEND_DIR = HERE.parents[2]
sys.path.insert(0, str(BACKEND_DIR))

from api.sources import REMOVED_SOURCES  # noqa: E402

CATALOG_TABLES = ["mcp_servers", "skills", "agents", "tools", "x402_services", "frameworks"]

# Labels with (a) no scraper module that will run in step 2 of this
# rebuild, and (b) no ToS/coverage reason to drop them either:
# BotMarket's own hand-curated rows ("official" = the modelcontextprotocol/
# servers GitHub org picks, "curated", "web_search" = BotMarket research),
# legacy rows from open GitHub awesome-lists that never had a refresh
# scraper built ("awesome-wong2", "awesome-mcp-servers", "awesome-appcypher"
# for mcp_servers; "awesome-a2a", "a2aproject" for agents/tools/frameworks),
# "xpay" (mcp_servers, no scraper, origin undocumented), and empty/NULL
# (hand-seeded skills tied to a specific registered agent via
# skills.agent_id — verified 2026-10-08: every skills row with a non-null
# agent_id has source NULL, and every such agent also has source NULL, so
# this FK never breaks across a rebuild that only ever preserves-or-deletes
# whole rows, never reassigns ids).
#
# NEVER wiped by this script, regardless of --run-scrapers.
NO_SCRAPER_PRESERVE_LABELS: set[str | None] = {
    None, "", "official", "modelcontextprotocol/servers", "curated",
    "web_search", "awesome-a2a", "a2aproject", "awesome-wong2",
    "awesome-mcp-servers", "awesome-appcypher", "xpay",
}

# "Dropped unless cross-source-merged with a surviving open source": these
# labels are NOT in NO_SCRAPER_PRESERVE_LABELS, so clear_catalog_table()
# below DELETEs every row carrying only this label, unconditionally —
# pulsemcp is frozen (v0beta sunset, 2026-09-18, no refresh mechanism) and
# REMOVED_SOURCES are the closed sources this rebuild exists to remove.
# The "merge" that keeps such a row's PUBLIC IDENTITY alive isn't a
# conditional skip in clear_catalog_table — it's the normal consequence of
# two other mechanisms running afterwards: (1) if the row also already
# carried an open-source label (e.g. sources=["pulsemcp","mcp.so"]), that
# open scraper's fresh run naturally reproduces an equivalent row (same
# canonical_key, same deterministic slug) once it re-scrapes; (2) either
# way, if a DIFFERENT open scraper also finds that same canonical_key for
# the first time, restore_public_slugs() below renames its slug back to
# the pre-wipe one. This set's only direct read is in
# removed_source_coverage()/build_report() — pure measurement of how many
# of these canonical_keys ended up covered by an open source, never a
# gate on what gets deleted.
DROP_IF_UNMERGED_LABELS: set[str] = {"pulsemcp"} | {r["label"] for r in REMOVED_SOURCES}

# (module, extra argv) run against staging for the full crawl. Table is
# whatever each module's own main() targets (several write more than one
# table — awesome_ai_agents: agents+frameworks; agents_a2a: agents via two
# sub-sources; git_skills: skills via four repos).
SCRAPER_RUNS: list[tuple[str, list[str]]] = [
    ("mcp_registry", []),
    ("docker_registry", []),
    ("hf_spaces", []),
    ("cline_mcp", []),
    ("mcpso", ["--full"]),
    ("apis_guru", []),
    ("agents_a2a", []),
    ("awesome_ai_agents", []),
    ("git_skills", []),
    ("x402_bazaar", []),
    ("github_repos", ["--profile", "mcp"]),
    ("github_repos", ["--profile", "skills"]),
    ("github_repos", ["--profile", "agents"]),
    ("npm_mcp", []),
]


def log(msg: str) -> None:
    print(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] {msg}", flush=True)


# ---------------------------------------------------------------------------
# step 1: copy
# ---------------------------------------------------------------------------

def copy_prod_to_staging(prod_db: str, staging_db: str) -> None:
    src = Path(prod_db)
    if not src.exists():
        raise SystemExit(f"prod DB not found: {prod_db}")
    log(f"copying {prod_db} -> {staging_db}")
    # .backup-style copy via sqlite3 so an in-flight WAL is captured cleanly.
    conn = sqlite3.connect(prod_db)
    try:
        dst = sqlite3.connect(staging_db)
        try:
            conn.backup(dst)
        finally:
            dst.close()
    finally:
        conn.close()
    log(f"staging DB ready: {staging_db} ({Path(staging_db).stat().st_size:,} bytes)")


# ---------------------------------------------------------------------------
# row labels + snapshot + clear + slug preservation
# ---------------------------------------------------------------------------

def _col_names(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def row_labels(source: Any, sources_json: Any) -> set[str]:
    labels: set[str] = set()
    if source:
        labels.add(str(source))
    if sources_json:
        try:
            extra = json.loads(sources_json)
            if isinstance(extra, list):
                labels.update(str(x) for x in extra if x)
        except (TypeError, ValueError):
            pass
    if not labels:
        labels.add("")
    return labels


def count_by_source(conn: sqlite3.Connection, table: str) -> dict[str, int]:
    if not _table_exists(conn, table):
        return {}
    cols = _col_names(conn, table)
    has_sources = "sources" in cols
    sel = f"SELECT source{', sources' if has_sources else ''} FROM {table}"
    counts: dict[str, int] = {}
    for row in conn.execute(sel):
        source = row[0]
        sources_json = row[1] if has_sources else None
        for label in row_labels(source, sources_json):
            counts[label] = counts.get(label, 0) + 1
    return counts


def snapshot_canonical_slugs(conn: sqlite3.Connection, table: str) -> dict[str, str]:
    cols = _col_names(conn, table)
    if not _table_exists(conn, table) or "canonical_key" not in cols:
        return {}
    return {
        r["canonical_key"]: r["slug"]
        for r in conn.execute(
            f"SELECT canonical_key, slug FROM {table} WHERE canonical_key IS NOT NULL"
        )
    }


def clear_catalog_table(conn: sqlite3.Connection, table: str) -> dict[str, int]:
    """DELETE every row this rebuild can regenerate. Rows whose every label
    is in NO_SCRAPER_PRESERVE_LABELS are left untouched. Returns
    {deleted, preserved}."""
    if not _table_exists(conn, table):
        return {"deleted": 0, "preserved": 0}
    cols = _col_names(conn, table)
    has_sources = "sources" in cols
    sel = f"SELECT id, source{', sources' if has_sources else ''} FROM {table}"
    to_delete: list[int] = []
    preserved = 0
    for row in conn.execute(sel):
        rid, source = row[0], row[1]
        sources_json = row[2] if has_sources else None
        labels = row_labels(source, sources_json)
        if labels <= NO_SCRAPER_PRESERVE_LABELS:
            preserved += 1
            continue
        to_delete.append(rid)
    if to_delete:
        conn.executemany(f"DELETE FROM {table} WHERE id = ?", [(i,) for i in to_delete])
    return {"deleted": len(to_delete), "preserved": preserved}


def restore_public_slugs(
    conn: sqlite3.Connection, table: str, old_snapshot: dict[str, str]
) -> dict[str, int]:
    """Rename any row whose canonical_key matches a pre-wipe snapshot entry
    but whose slug drifted (closed source -> open source handoff) back to
    its old public slug. Skips (and counts) a rare slug collision instead
    of crashing."""
    if not old_snapshot or not _table_exists(conn, table):
        return {"renamed": 0, "collisions": 0}
    if "canonical_key" not in _col_names(conn, table):
        return {"renamed": 0, "collisions": 0}
    renamed = 0
    collisions = 0
    rows = conn.execute(
        f"SELECT id, canonical_key, slug FROM {table} WHERE canonical_key IS NOT NULL"
    ).fetchall()
    for row in rows:
        old_slug = old_snapshot.get(row["canonical_key"])
        if not old_slug or old_slug == row["slug"]:
            continue
        taken = conn.execute(
            f"SELECT 1 FROM {table} WHERE slug = ? AND id <> ?", (old_slug, row["id"])
        ).fetchone()
        if taken:
            collisions += 1
            continue
        conn.execute(f"UPDATE {table} SET slug = ? WHERE id = ?", (old_slug, row["id"]))
        renamed += 1
    return {"renamed": renamed, "collisions": collisions}


# ---------------------------------------------------------------------------
# step 2: run scrapers against staging
# ---------------------------------------------------------------------------

def run_scrapers(staging_db: str, *, python_exe: str, verbose: bool = False) -> dict[str, int]:
    env = dict(os.environ)
    env["BOTMARKET_DB"] = staging_db
    rc_by_module: dict[str, int] = {}
    for module, argv in SCRAPER_RUNS:
        key = f"{module}:{':'.join(argv)}" if argv else module
        log(f"running {key} against staging ...")
        cmd = [python_exe, "-m", f"api.scripts.ingest.{module}", *argv]
        if verbose:
            cmd.append("--verbose")
        proc = subprocess.run(cmd, cwd=str(BACKEND_DIR), env=env,
                              capture_output=True, text=True)
        for line in (proc.stdout or "").splitlines():
            print(f"  {key}: {line}")
        if proc.returncode != 0:
            print(f"warning: {key} exited {proc.returncode}", file=sys.stderr)
            for line in (proc.stderr or "").splitlines()[-20:]:
                print(f"  {key} stderr: {line}", file=sys.stderr)
        rc_by_module[key] = proc.returncode
    return rc_by_module


def run_fts_rebuild(db_path: str, *, python_exe: str) -> int:
    env = dict(os.environ)
    env["BOTMARKET_DB"] = db_path
    proc = subprocess.run(
        [python_exe, "-m", "api.scripts.migrate_v3_fts"],
        cwd=str(BACKEND_DIR), env=env, capture_output=True, text=True,
    )
    print(proc.stdout)
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
    return proc.returncode


# ---------------------------------------------------------------------------
# step 4: report
# ---------------------------------------------------------------------------

def removed_source_coverage(
    old_conn: sqlite3.Connection, new_conn: sqlite3.Connection, table: str
) -> dict[str, int]:
    """How many canonical_keys that used to carry a REMOVED_SOURCES label
    (pre-rebuild) are ALSO present in the rebuilt table (any label) —
    measurement only, does not affect what gets kept or dropped."""
    if "canonical_key" not in _col_names(old_conn, table):
        return {"removed_source_keys": 0, "covered_by_open_source": 0}
    cols = _col_names(old_conn, table)
    has_sources = "sources" in cols
    sel = f"SELECT canonical_key, source{', sources' if has_sources else ''} FROM {table} WHERE canonical_key IS NOT NULL"
    removed_keys: set[str] = set()
    for row in old_conn.execute(sel):
        ck, source = row[0], row[1]
        sources_json = row[2] if has_sources else None
        if row_labels(source, sources_json) & DROP_IF_UNMERGED_LABELS.union(
            {r["label"] for r in REMOVED_SOURCES}
        ):
            removed_keys.add(ck)
    if not removed_keys:
        return {"removed_source_keys": 0, "covered_by_open_source": 0}
    new_keys = {
        r[0] for r in new_conn.execute(
            f"SELECT canonical_key FROM {table} WHERE canonical_key IS NOT NULL"
        )
    }
    return {
        "removed_source_keys": len(removed_keys),
        "covered_by_open_source": len(removed_keys & new_keys),
    }


def build_report(prod_db: str, staging_db: str) -> dict[str, Any]:
    old_conn = sqlite3.connect(prod_db)
    old_conn.row_factory = sqlite3.Row
    new_conn = sqlite3.connect(staging_db)
    new_conn.row_factory = sqlite3.Row
    try:
        report: dict[str, Any] = {"tables": {}}
        for table in CATALOG_TABLES:
            old_counts = count_by_source(old_conn, table)
            new_counts = count_by_source(new_conn, table)
            old_total = sum(old_counts.values())
            new_total = sum(new_counts.values())
            removed_labels = {r["label"] for r in REMOVED_SOURCES}
            old_total_minus_removed = sum(
                v for k, v in old_counts.items() if k not in removed_labels
            )
            coverage = removed_source_coverage(old_conn, new_conn, table)
            gate_baseline = old_total_minus_removed or old_total
            passes_gate = new_total >= 0.5 * gate_baseline if gate_baseline else True
            report["tables"][table] = {
                "old_total": old_total,
                "new_total": new_total,
                "old_total_minus_removed_sources": old_total_minus_removed,
                "old_counts_by_source": old_counts,
                "new_counts_by_source": new_counts,
                "removed_source_coverage": coverage,
                "passes_50pct_gate_vs_old_minus_removed": passes_gate,
            }
        return report
    finally:
        old_conn.close()
        new_conn.close()


def print_report(report: dict[str, Any]) -> None:
    for table, data in report["tables"].items():
        print(f"\n=== {table} ===")
        print(f"  old total:                    {data['old_total']:,}")
        print(f"  old total (minus removed src): {data['old_total_minus_removed_sources']:,}")
        print(f"  new total:                    {data['new_total']:,}")
        cov = data["removed_source_coverage"]
        if cov["removed_source_keys"]:
            pct = 100 * cov["covered_by_open_source"] / cov["removed_source_keys"]
            print(f"  removed-source canonical_keys now covered by an open source: "
                  f"{cov['covered_by_open_source']:,}/{cov['removed_source_keys']:,} ({pct:.1f}%)")
        gate = "OK" if data["passes_50pct_gate_vs_old_minus_removed"] else "FAILS — do not swap without review"
        print(f"  50% gate (new >= 50% of old-minus-removed): {gate}")
        print("  by source (old -> new):")
        labels = sorted(set(data["old_counts_by_source"]) | set(data["new_counts_by_source"]),
                        key=lambda l: -(data["new_counts_by_source"].get(l, 0)))
        for label in labels:
            old_n = data["old_counts_by_source"].get(label, 0)
            new_n = data["new_counts_by_source"].get(label, 0)
            print(f"    {label or '(none)':30s} {old_n:>8,} -> {new_n:>8,}")


# ---------------------------------------------------------------------------
# step 5: swap
# ---------------------------------------------------------------------------

def swap_table(prod_db_path: str, staging_db_path: str, table: str, *, min_ratio: float = 0.5) -> str:
    """One table, one transaction. Returns 'swapped' | 'skipped-gate' |
    'skipped-missing'."""
    conn = sqlite3.connect(prod_db_path)
    try:
        if not _table_exists(conn, table):
            return "skipped-missing"
        conn.execute("ATTACH DATABASE ? AS staging", (staging_db_path,))
        try:
            old_count = conn.execute(f"SELECT COUNT(*) FROM main.{table}").fetchone()[0]
            removed_labels = {r["label"] for r in REMOVED_SOURCES}
            old_counts = count_by_source(conn, table)
            old_minus_removed = sum(v for k, v in old_counts.items() if k not in removed_labels) or old_count
            new_count = conn.execute(f"SELECT COUNT(*) FROM staging.{table}").fetchone()[0]
            if old_minus_removed and new_count < min_ratio * old_minus_removed:
                log(f"SKIP swap of {table}: new={new_count} < {min_ratio:.0%} of "
                    f"old-minus-removed={old_minus_removed} — needs manual review")
                return "skipped-gate"
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(f"DELETE FROM main.{table}")
            cols = ",".join(r[1] for r in conn.execute(f"PRAGMA table_info({table})"))
            conn.execute(f"INSERT INTO main.{table} ({cols}) SELECT {cols} FROM staging.{table}")
            new_max_id = conn.execute(f"SELECT COALESCE(MAX(id), 0) FROM main.{table}").fetchone()[0]
            if conn.execute("SELECT 1 FROM sqlite_sequence WHERE name = ?", (table,)).fetchone():
                conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = ?", (new_max_id, table))
            else:
                conn.execute("INSERT INTO sqlite_sequence(name, seq) VALUES (?, ?)", (table, new_max_id))
            conn.commit()
            log(f"swapped {table}: {old_count:,} -> {new_count:,} rows")
            return "swapped"
        finally:
            conn.execute("DETACH DATABASE staging")
    finally:
        conn.close()


def swap_all(prod_db_path: str, staging_db_path: str) -> dict[str, str]:
    return {table: swap_table(prod_db_path, staging_db_path, table) for table in CATALOG_TABLES}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prod-db", required=True)
    p.add_argument("--staging-db", required=True)
    p.add_argument("--copy-prod", action="store_true", help="copy prod DB to staging (step 1)")
    p.add_argument("--run-scrapers", action="store_true",
                   help="wipe regeneratable rows in staging + run every open scraper (step 2+3)")
    p.add_argument("--python", default=sys.executable, help="python executable for scraper subprocesses")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--report", action="store_true", help="print the before/after report (step 4)")
    p.add_argument("--swap", action="store_true",
                   help="replace prod's catalog tables with staging's, one table per "
                        "transaction, skipping any table that fails the 50%% gate (step 5). "
                        "Requires a prod backup already taken.")
    p.add_argument("--yes", action="store_true", help="skip the --swap confirmation prompt")
    ns = p.parse_args(argv)

    if ns.copy_prod:
        copy_prod_to_staging(ns.prod_db, ns.staging_db)

    if ns.run_scrapers:
        conn = sqlite3.connect(ns.staging_db)
        conn.row_factory = sqlite3.Row
        try:
            snapshots: dict[str, dict[str, str]] = {}
            for table in CATALOG_TABLES:
                snapshots[table] = snapshot_canonical_slugs(conn, table)
                result = clear_catalog_table(conn, table)
                log(f"{table}: cleared {result['deleted']:,} regeneratable rows, "
                    f"preserved {result['preserved']:,} manual/legacy rows")
            conn.commit()
        finally:
            conn.close()

        rc_by_module = run_scrapers(ns.staging_db, python_exe=ns.python, verbose=ns.verbose)
        failed_modules = [m for m, rc in rc_by_module.items() if rc != 0]
        if failed_modules:
            log("=" * 70)
            log(f"WARNING: {len(failed_modules)} scraper(s) exited non-zero — staging may be "
                "INCOMPLETE for those sources. The 50% gate checks TOTAL rows per table, so a "
                "failed source can still slip through if others compensate. Review before --swap:")
            for m in failed_modules:
                log(f"  FAILED: {m} (rc={rc_by_module[m]})")
            log("=" * 70)

        conn = sqlite3.connect(ns.staging_db)
        conn.row_factory = sqlite3.Row
        try:
            for table in CATALOG_TABLES:
                res = restore_public_slugs(conn, table, snapshots.get(table, {}))
                if res["renamed"] or res["collisions"]:
                    log(f"{table}: restored {res['renamed']:,} public slugs "
                        f"({res['collisions']} collisions skipped)")
            conn.commit()
        finally:
            conn.close()

    if ns.report:
        report = build_report(ns.prod_db, ns.staging_db)
        print_report(report)

    if ns.swap:
        if not ns.yes:
            print(f"About to swap catalog tables in {ns.prod_db} from {ns.staging_db}.")
            print("This REQUIRES a verified backup of prod-db already taken "
                  "(sqlite3 ... .backup ...).")
            if input("Type 'swap' to continue: ").strip() != "swap":
                print("aborted")
                return 1
        results = swap_all(ns.prod_db, ns.staging_db)
        for table, outcome in results.items():
            print(f"  {table}: {outcome}")
        if any(v == "swapped" for v in results.values()):
            rc = run_fts_rebuild(ns.prod_db, python_exe=ns.python)
            if rc != 0:
                print("error: FTS rebuild failed after swap — check /v1/search", file=sys.stderr)
                return 1
        if any(v == "skipped-gate" for v in results.values()):
            print("warning: one or more tables skipped the 50% gate — review the report "
                  "and swap them manually once the coverage gap is understood", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
