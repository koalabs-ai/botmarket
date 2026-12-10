#!/usr/bin/env bash
# run-ingest-weekly.sh — canonical BotMarket v3 ingest run (T-3.2).
# Usage: bash scripts/run-ingest-weekly.sh   (normalmente vía botmarket-ingest.service)
# Invoked by botmarket-ingest.service (systemd user timer, weekly).
# Every scraper is idempotent (upsert by canonical_key); failures in one
# source never abort the run — summary lines go to the journal.
# Runbook: 99_docs/runbooks/botmarket-ingest.md
#
# Exit-code semantics (Bug 2e55f5f8 — fix 2026-08-15):
#   rc=0 — pipeline completed (all sources attempted, FTS rebuild OK).
#   rc=1 — pipeline did NOT complete (FTS rebuild failed; the DB is
#          consistent with the partial ingest and /v1/search sees the new rows).
# Per-source failures are tracked in the WEEKLY-INGEST-DONE summary line
# so they remain visible in the journal without aborting the run.
set -u
# Regla #26 (2026-09-14): el servidor vive en backend/; el .venv queda en la raíz.
cd /opt/botmarket/backend || exit 2
export BOTMARKET_DB=/opt/botmarket/backend/data/botmarket.db
PY=/opt/botmarket/.venv/bin/python

# Canonical source list (F1+F2) — OPEN sources only (api.sources.SOURCES,
# `open: True`); test_sources.py::test_weekly_sources_are_all_open fails the
# build if a closed source sneaks back in here. agent_ai stays out:
# Cloudflare-blocked since 2026-08-01 — re-enable behind `--source agent-ai`
# if that changes. docker_mcp -> docker_registry (Docker Hub da 403 desde la
# pagina 2 sin login).
#
# Removed 2026-10-08 (closed sources, see api.sources.REMOVED_SOURCES for
# the dated reason each one was taken out): glama (2026-09-18, non-compete
# clause in its API Data License), smithery (terms not locatable), skillsmp
# (terms prohibit systematic download), aiagentsdirectory (terms prohibit
# "unauthorized data collection"), apify (terms restrict redistributing
# store listings). Their scraper modules and dedicated tests were deleted;
# their rows were removed from the catalog by api/scripts/rebuild_catalog.py.
SOURCES="mcp_registry docker_registry hf_spaces x402_bazaar cline_mcp apis_guru agents_a2a git_skills mcpso awesome_ai_agents"

succeeded=0
failed=0
for src in $SOURCES; do
  echo "===== $(date -Is) START $src ====="
  if "$PY" -m "api.scripts.ingest.$src"; then
    succeeded=$((succeeded + 1))
  else
    failed=$((failed + 1))
    echo "warn: source=$src exited non-zero; continuing (per-source failure is non-fatal)"
  fi
  echo "===== $(date -Is) END $src ====="
done

# npm_mcp (added 2026-10-08): primary, independent discovery — not a
# re-scrape of any third-party listing — for downloads_weekly. No date
# filter, so it runs its full keyword sweep every week (cheap: low
# thousands of packages).
# github_repos moved OUT of this weekly run on 2026-11-15 (item ad9277bc):
# it now has its own daily incremental job (run-ingest-daily.sh,
# botmarket-ingest-daily.timer) using --since <yesterday>. That was the
# cause of the 9-nov timeout (TimeoutStartSec=10800) — github_repos sleeps
# through the Search API's rate limit across 3 profiles, and combined with
# npm_mcp's full sweep the weekly run no longer fit in 3h.

echo "===== $(date -Is) START npm_mcp ====="
if "$PY" -m api.scripts.ingest.npm_mcp; then
  succeeded=$((succeeded + 1))
else
  failed=$((failed + 1))
  echo "warn: source=npm_mcp exited non-zero; continuing (per-source failure is non-fatal)"
fi
echo "===== $(date -Is) END npm_mcp ====="

# pypi_mcp (added 2026-11-15, item 9fe23d84): enrichment, not discovery —
# PyPI has no search API. Reads rows mcp_registry.py already pinned to a
# pypi package name plus Python GitHub repos already in the DB, then fills
# downloads_weekly from pypistats. Runs after mcp_registry (above, in
# SOURCES) so this week's registry rows are there to read.
echo "===== $(date -Is) START pypi_mcp ====="
if "$PY" -m api.scripts.ingest.pypi_mcp; then
  succeeded=$((succeeded + 1))
else
  failed=$((failed + 1))
  echo "warn: source=pypi_mcp exited non-zero; continuing (non-fatal)"
fi
echo "===== $(date -Is) END pypi_mcp ====="

# Freeze pulsemcp rows (v0beta sunset; idempotent, no-op after first run).
if ! "$PY" -m api.scripts.ingest.pulsemcp_sunset --apply; then
  failed=$((failed + 1))
  echo "warn: pulsemcp_sunset exited non-zero; continuing (non-fatal)"
fi

# Real stars, licence and repo status from GitHub, for rows not checked in 30 days.
# Reads GITHUB_TOKEN like github_repos; without it this is a no-op.
if ! "$PY" -m api.scripts.github_backfill; then
  failed=$((failed + 1))
  echo "warn: github_backfill exited non-zero; continuing (non-fatal)"
fi

# Names, categories, duplicates, install paths, what is shown (api/quality.py). Scrapers refresh
# names and add rows, so this runs after them. Non-fatal: new rows are simply listed unjudged.
if ! "$PY" -m api.scripts.quality_pass --apply; then
  failed=$((failed + 1))
  echo "warn: quality_pass exited non-zero; continuing (non-fatal)"
fi

# FTS rebuild post-bulk (T-3.3) so /v1/search sees the new rows.
# This is the pipeline-completion signal: if it fails, the weekly run
# did not finish and the systemd unit must report rc=1 so on-call notices.
if "$PY" -m api.scripts.migrate_v3_fts; then
  echo "===== $(date -Is) WEEKLY-INGEST-DONE rc=0 succeeded=$succeeded failed=$failed ====="
  exit 0
fi

echo "===== $(date -Is) WEEKLY-INGEST-DONE rc=1 succeeded=$succeeded failed=$failed ====="
exit 1
