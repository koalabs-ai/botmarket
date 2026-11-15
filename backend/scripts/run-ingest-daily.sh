#!/usr/bin/env bash
# run-ingest-daily.sh — daily incremental GitHub refresh (item ad9277bc).
# Usage: bash scripts/run-ingest-daily.sh   (normalmente vía botmarket-ingest-daily.service)
# Invoked by botmarket-ingest-daily.service (systemd user timer, daily).
#
# Runs github_repos.py --since <yesterday> for all 3 profiles (mcp, skills,
# agents): updates stars/pushed_at/license/language for rows already in the
# catalog and picks up new repos pushed in the last day — much cheaper than
# the weekly full sweep. Each profile is bounded by PER_PROFILE_TIMEOUT_S so
# a single profile stuck sleeping through GitHub's rate limit cannot by
# itself blow the unit's TimeoutStartSec; failures are per-profile
# non-fatal, same convention as run-ingest-weekly.sh.
#
# Exit-code semantics: rc=0 if every profile was attempted (even if some
# failed/timed out) — a daily refresh is best-effort by design, the weekly
# full sweep (run-ingest-weekly.sh) remains the correctness backstop.
# Runbook for this unit: see koa-todo item eb0bdffb (99_docs/runbooks/
# botmarket-ingest.md daily-job section, pending).
set -u
cd /opt/botmarket/backend || exit 2
export BOTMARKET_DB=/opt/botmarket/backend/data/botmarket.db
PY=/opt/botmarket/.venv/bin/python

# Budget per profile, well under the unit's TimeoutStartSec (see
# botmarket-ingest-daily.service) so 3 profiles always leave room to finish.
PER_PROFILE_TIMEOUT_S="${PER_PROFILE_TIMEOUT_S:-480}"
SINCE_DATE="$(date -u -d '-1 day' +%F)"

succeeded=0
failed=0
for profile in mcp skills agents; do
  echo "===== $(date -Is) START github_repos:$profile since=$SINCE_DATE ====="
  if timeout "$PER_PROFILE_TIMEOUT_S" "$PY" -m api.scripts.ingest.github_repos \
      --profile "$profile" --since "$SINCE_DATE"; then
    succeeded=$((succeeded + 1))
  else
    failed=$((failed + 1))
    echo "warn: source=github_repos:$profile exited non-zero or timed out; continuing (per-profile failure is non-fatal)"
  fi
  echo "===== $(date -Is) END github_repos:$profile ====="
done

echo "===== $(date -Is) START freshness_check ====="
if "$PY" -m api.scripts.freshness_check; then
  :
else
  echo "warn: freshness_check exited non-zero; continuing (non-fatal, does not fail the ingest)"
fi
echo "===== $(date -Is) END freshness_check ====="

echo "===== $(date -Is) DAILY-INGEST-DONE rc=0 succeeded=$succeeded failed=$failed ====="
exit 0
