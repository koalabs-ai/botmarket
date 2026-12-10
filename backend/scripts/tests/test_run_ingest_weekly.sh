#!/usr/bin/env bash
# test_run_ingest_weekly.sh — regression tests for the fix to bug 2e55f5f8.
# Usage: bash scripts/tests/test_run_ingest_weekly.sh
# Description: hermetic bash-level regression suite for run-ingest-weekly.sh
# exit-code semantics. Stubs the scraper invocations; never touches the
# real network or DB.
#
# Bug premise: botmarket-ingest.service exits rc=1 every week because
# run-ingest-weekly.sh propagates any single source's exit code to the
# final rc, even though the script's own comment says "failures in one
# source never abort the run". The fix:
#   - rc=0  if the pipeline completed (all sources attempted + FTS rebuild OK).
#   - rc=1  only if FTS rebuild failed (the pipeline-completion signal).
# Per-source failures are tracked in the WEEKLY-INGEST-DONE summary line.
#
# Strategy: substitute a stub `python` that returns configurable exit codes
# from a per-test rc-map file. The script under test is exercised end-to-end
# (real bash, real control flow) — only the scraper invocations are mocked.
#
# Usage: bash scripts/tests/test_run_ingest_weekly.sh
# Exits non-zero on the first failing test.
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT_UNDER_TEST="${SCRIPT_DIR}/../run-ingest-weekly.sh"

if [ ! -f "$SCRIPT_UNDER_TEST" ]; then
  echo "FAIL: script not found at $SCRIPT_UNDER_TEST" >&2
  exit 2
fi

PASS=0
FAIL=0

# ----------------------------------------------------------------------
# Test harness
# ----------------------------------------------------------------------

# make_fixture <name>
#   Creates an isolated temp dir with a fake `botmarket-v3/` tree:
#     - .venv/bin/python  → stub that reads rc map from $STUB_RC_FILE
#     - backend/data/botmarket.db → empty file
#   Writes the path to FAKE_HOME so the script's hardcoded `/opt/botmarket`
#   cd target can be redirected via a wrapper. We achieve isolation by
#   `sed`-rewriting the script in $TMPDIR to a relocatable copy.
make_fixture() {
  local tmp
  tmp="$(mktemp -d -t botmarket-ingest-test.XXXXXX)"
  mkdir -p "$tmp/botmarket-v3/.venv/bin" "$tmp/botmarket-v3/backend/data"
  touch "$tmp/botmarket-v3/backend/data/botmarket.db"

  # Stub python: parses `-m <module> [--apply]` and returns the rc
  # configured in $STUB_RC_FILE. If the module is not in the rc map, exits 0.
  cat > "$tmp/botmarket-v3/.venv/bin/python" <<'PY'
#!/usr/bin/env bash
# Stub python: respects STUB_RC_FILE with `<module>=<rc>` lines.
module=""
apply=0
while [ $# -gt 0 ]; do
  case "$1" in
    -m) module="$2"; shift 2 ;;
    --apply) apply=1; shift ;;
    *) shift ;;
  esac
done
rc=0
if [ -n "${STUB_RC_FILE:-}" ] && [ -f "$STUB_RC_FILE" ]; then
  # Look up exact module, then "migrate_v3_fts" key as generic FTS signal.
  if grep -q "^${module}=" "$STUB_RC_FILE" 2>/dev/null; then
    rc="$(grep "^${module}=" "$STUB_RC_FILE" | head -1 | cut -d= -f2)"
  fi
fi
echo "stub: module=${module} apply=${apply} rc=${rc}"
exit "$rc"
PY
  chmod +x "$tmp/botmarket-v3/.venv/bin/python"

  # Sanity: the fixture is functionally a real botmarket-v3 tree.
  printf '%s\n' "$tmp"
}

# make_relocatable_script <orig> <fake_home>
#   Rewrite the script's hardcoded paths (/opt/botmarket) so it
#   can run against the fixture. Returns the path to the rewritten copy.
make_relocatable_script() {
  local orig="$1" fake_home="$2"
  local rewritten="${fake_home}/run-ingest-weekly.sh"
  sed "s|/opt/botmarket|${fake_home}/botmarket-v3|g" "$orig" > "$rewritten"
  chmod +x "$rewritten"
  printf '%s\n' "$rewritten"
}

# write_rc_map <fixture_home> <kv...>
#   Writes the rc map file consumed by the stub python.
write_rc_map() {
  local fixture_home="$1"; shift
  local map="${fixture_home}/rc_map.conf"
  : > "$map"
  for kv in "$@"; do
    printf '%s\n' "$kv" >> "$map"
  done
  printf '%s\n' "$map"
}

# run_case <label> <fake_home> <rc_map> <expected_rc>
# shellcheck disable=SC2317  # invoked indirectly from case drivers below
run_case() {
  local label="$1" fake_home="$2" rc_map="$3" expected_rc="$4"
  local rewritten
  rewritten="$(make_relocatable_script "$SCRIPT_UNDER_TEST" "$fake_home")"
  local out actual_rc
  out="$(STUB_RC_FILE="$rc_map" "$rewritten" 2>&1)"
  actual_rc=$?
  if [ "$actual_rc" -eq "$expected_rc" ]; then
    PASS=$((PASS + 1))
    printf 'PASS  %s (rc=%d)\n' "$label" "$actual_rc"
  else
    FAIL=$((FAIL + 1))
    printf 'FAIL  %s (expected rc=%d, got rc=%d)\n' "$label" "$expected_rc" "$actual_rc"
    printf '      output:\n'
    printf '      %s\n' "$out" | sed 's/^/      /'
  fi
}

# run_case_with_assertions <label> <fake_home> <rc_map> <expected_rc> <grep_pattern>
# shellcheck disable=SC2317  # invoked indirectly from case drivers below
run_case_with_assertions() {
  local label="$1" fake_home="$2" rc_map="$3" expected_rc="$4" pattern="$5"
  local rewritten
  rewritten="$(make_relocatable_script "$SCRIPT_UNDER_TEST" "$fake_home")"
  local out actual_rc
  out="$(STUB_RC_FILE="$rc_map" "$rewritten" 2>&1)"
  actual_rc=$?
  local grep_ok=1
  if ! printf '%s' "$out" | grep -q -- "$pattern"; then
    grep_ok=0
  fi
  if [ "$actual_rc" -eq "$expected_rc" ] && [ "$grep_ok" -eq 1 ]; then
    PASS=$((PASS + 1))
    printf 'PASS  %s (rc=%d, pattern=%q)\n' "$label" "$actual_rc" "$pattern"
  else
    FAIL=$((FAIL + 1))
    printf 'FAIL  %s (rc=%d expected %d, grep_ok=%d, pattern=%q)\n' \
      "$label" "$actual_rc" "$expected_rc" "$grep_ok" "$pattern"
    printf '      output:\n'
    printf '      %s\n' "$out" | sed 's/^/      /'
  fi
}

# ----------------------------------------------------------------------
# Cases
# ----------------------------------------------------------------------

# Source counts below reflect the 2026-11-15 changes: github_repos moved to
# the daily job (item ad9277bc), and pypi_mcp was added (item 9fe23d84), so
# the weekly script's succeeded-counted steps are the 10 SOURCES + npm_mcp +
# pypi_mcp = 12 total.

# Case 1: green path — every source succeeds, FTS rebuild succeeds.
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP")"
run_case_with_assertions \
  "all-sources-OK" \
  "$TMP" "$RCMAP" 0 \
  "WEEKLY-INGEST-DONE rc=0 succeeded=12 failed=0"

# Case 2: BUG REGRESSION — a source fails (the actual bug 2e55f5f8 scenario).
# Pre-fix script returned rc=1, marking the unit as failed. Post-fix: rc=0
# because the pipeline completed (other sources + FTS all OK).
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP" \
  "api.scripts.ingest.docker_registry=1")"
run_case_with_assertions \
  "single-source-fails-rc0" \
  "$TMP" "$RCMAP" 0 \
  "WEEKLY-INGEST-DONE rc=0 succeeded=11 failed=1"

# Case 3: multiple sources fail (mcp_registry + mcpso).
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP" \
  "api.scripts.ingest.mcp_registry=1" \
  "api.scripts.ingest.mcpso=1")"
run_case_with_assertions \
  "two-sources-fail-rc0" \
  "$TMP" "$RCMAP" 0 \
  "WEEKLY-INGEST-DONE rc=0 succeeded=10 failed=2"

# Case 4: every source fails (worst case flaky upstream) — still rc=0
# because the pipeline ran end-to-end and FTS rebuild succeeded.
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP" \
  "api.scripts.ingest.mcp_registry=1" \
  "api.scripts.ingest.docker_registry=1" \
  "api.scripts.ingest.hf_spaces=1" \
  "api.scripts.ingest.x402_bazaar=1" \
  "api.scripts.ingest.cline_mcp=1" \
  "api.scripts.ingest.apis_guru=1" \
  "api.scripts.ingest.agents_a2a=1" \
  "api.scripts.ingest.git_skills=1" \
  "api.scripts.ingest.mcpso=1" \
  "api.scripts.ingest.awesome_ai_agents=1" \
  "api.scripts.ingest.npm_mcp=1" \
  "api.scripts.ingest.pypi_mcp=1")"
run_case_with_assertions \
  "all-sources-fail-rc0" \
  "$TMP" "$RCMAP" 0 \
  "WEEKLY-INGEST-DONE rc=0 succeeded=0 failed=12"

# Case 5: pipeline aborted — FTS rebuild fails. rc=1 (on-call must notice).
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP" \
  "api.scripts.migrate_v3_fts=1")"
run_case_with_assertions \
  "fts-rebuild-fails-rc1" \
  "$TMP" "$RCMAP" 1 \
  "WEEKLY-INGEST-DONE rc=1 succeeded=12 failed=0"

# Case 6: source fail + FTS fail — pipeline aborts, rc=1.
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP" \
  "api.scripts.ingest.docker_registry=1" \
  "api.scripts.migrate_v3_fts=1")"
run_case_with_assertions \
  "source-and-fts-fail-rc1" \
  "$TMP" "$RCMAP" 1 \
  "WEEKLY-INGEST-DONE rc=1 succeeded=11 failed=1"

# Case 7: pulsemcp_sunset fails (downstream of source loop) — counted but
# pipeline still completes if FTS rebuild OK.
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP" \
  "api.scripts.ingest.pulsemcp_sunset=1")"
run_case_with_assertions \
  "pulsemcp-sunset-fails-rc0" \
  "$TMP" "$RCMAP" 0 \
  "WEEKLY-INGEST-DONE rc=0 succeeded=12 failed=1"

# ----------------------------------------------------------------------
# Summary
# ----------------------------------------------------------------------

echo
echo "============================================================"
printf 'Total: %d passed, %d failed\n' "$PASS" "$FAIL"
if [ "$FAIL" -gt 0 ]; then
  exit 1
fi
exit 0
