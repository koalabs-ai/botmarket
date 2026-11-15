#!/usr/bin/env bash
# test_run_ingest_daily.sh — regression tests for run-ingest-daily.sh
# (item ad9277bc: daily incremental GitHub refresh).
# Usage: bash scripts/tests/test_run_ingest_daily.sh
#
# Hermetic bash-level suite: stubs the github_repos invocation (3 profiles),
# never touches the real network or DB. Same fixture pattern as
# test_run_ingest_weekly.sh, minus the extra sources/FTS steps the daily
# script does not run.
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT_UNDER_TEST="${SCRIPT_DIR}/../run-ingest-daily.sh"

if [ ! -f "$SCRIPT_UNDER_TEST" ]; then
  echo "FAIL: script not found at $SCRIPT_UNDER_TEST" >&2
  exit 2
fi

PASS=0
FAIL=0

make_fixture() {
  local tmp
  tmp="$(mktemp -d -t botmarket-ingest-daily-test.XXXXXX)"
  mkdir -p "$tmp/botmarket-v3/.venv/bin" "$tmp/botmarket-v3/backend/data"
  touch "$tmp/botmarket-v3/backend/data/botmarket.db"

  # Stub python: parses `-m <module> --profile <p> --since <d>` and returns
  # the rc configured in $STUB_RC_FILE under key "<module>:<profile>" (falls
  # back to "<module>" alone). Also stub `timeout <n> <python> ...` by
  # making $tmp/botmarket-v3/.venv/bin/python itself the thing invoked
  # through the real `timeout` binary — no need to stub `timeout`.
  cat > "$tmp/botmarket-v3/.venv/bin/python" <<'PY'
#!/usr/bin/env bash
module=""
profile=""
since=""
while [ $# -gt 0 ]; do
  case "$1" in
    -m) module="$2"; shift 2 ;;
    --profile) profile="$2"; shift 2 ;;
    --since) since="$2"; shift 2 ;;
    *) shift ;;
  esac
done
key="${module}:${profile}"
rc=0
if [ -n "${STUB_RC_FILE:-}" ] && [ -f "$STUB_RC_FILE" ]; then
  if grep -q "^${key}=" "$STUB_RC_FILE" 2>/dev/null; then
    rc="$(grep "^${key}=" "$STUB_RC_FILE" | head -1 | cut -d= -f2)"
  elif grep -q "^${module}=" "$STUB_RC_FILE" 2>/dev/null; then
    rc="$(grep "^${module}=" "$STUB_RC_FILE" | head -1 | cut -d= -f2)"
  fi
fi
echo "stub: module=${module} profile=${profile} since=${since} rc=${rc}"
if [ "$rc" = "sleep" ]; then
  sleep 5
  exit 0
fi
exit "$rc"
PY
  chmod +x "$tmp/botmarket-v3/.venv/bin/python"
  printf '%s\n' "$tmp"
}

make_relocatable_script() {
  local orig="$1" fake_home="$2"
  local rewritten="${fake_home}/run-ingest-daily.sh"
  sed "s|/opt/botmarket|${fake_home}/botmarket-v3|g" "$orig" > "$rewritten"
  chmod +x "$rewritten"
  printf '%s\n' "$rewritten"
}

write_rc_map() {
  local fixture_home="$1"; shift
  local map="${fixture_home}/rc_map.conf"
  : > "$map"
  for kv in "$@"; do
    printf '%s\n' "$kv" >> "$map"
  done
  printf '%s\n' "$map"
}

# shellcheck disable=SC2317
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

# Case 1: all 3 profiles succeed -> rc=0, succeeded=3 failed=0.
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP")"
run_case_with_assertions \
  "all-profiles-OK" \
  "$TMP" "$RCMAP" 0 \
  "DAILY-INGEST-DONE rc=0 succeeded=3 failed=0"

# Case 2: one profile fails -> still rc=0 (best-effort daily refresh),
# counted as failed.
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP" \
  "api.scripts.ingest.github_repos:skills=1")"
run_case_with_assertions \
  "one-profile-fails-rc0" \
  "$TMP" "$RCMAP" 0 \
  "DAILY-INGEST-DONE rc=0 succeeded=2 failed=1"

# Case 3: a profile hangs past PER_PROFILE_TIMEOUT_S -> `timeout` kills it
# (non-zero rc), counted as failed, run continues to the next profile.
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP" \
  "api.scripts.ingest.github_repos:mcp=sleep")"
export PER_PROFILE_TIMEOUT_S=1
run_case_with_assertions \
  "profile-timeout-is-non-fatal" \
  "$TMP" "$RCMAP" 0 \
  "DAILY-INGEST-DONE rc=0 succeeded=2 failed=1"
unset PER_PROFILE_TIMEOUT_S

# Case 4: every profile fails -> rc=0 still (daily is best-effort; the
# weekly full sweep is the correctness backstop).
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP" \
  "api.scripts.ingest.github_repos:mcp=1" \
  "api.scripts.ingest.github_repos:skills=1" \
  "api.scripts.ingest.github_repos:agents=1")"
run_case_with_assertions \
  "all-profiles-fail-rc0" \
  "$TMP" "$RCMAP" 0 \
  "DAILY-INGEST-DONE rc=0 succeeded=0 failed=3"

# Case 5: uses yesterday's date in --since, not a fixed/full crawl.
TMP="$(make_fixture)"
RCMAP="$(write_rc_map "$TMP")"
YESTERDAY="$(date -u -d '-1 day' +%F)"
run_case_with_assertions \
  "uses_since_yesterday" \
  "$TMP" "$RCMAP" 0 \
  "since=${YESTERDAY}"

echo
echo "============================================================"
printf 'Total: %d passed, %d failed\n' "$PASS" "$FAIL"
if [ "$FAIL" -gt 0 ]; then
  exit 1
fi
exit 0
