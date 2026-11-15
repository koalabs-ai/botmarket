#!/usr/bin/env bash
# smoke-botmarket.sh — post-deploy smoke for BotMarket v3 (KOA rule #10).
#
# Usage: ./scripts/smoke-botmarket.sh [base-url]   (default https://botmarket.bot)
#
# Checks the rendered artifacts, not just /health: home HTML carries the theme,
# the API serves the new F-phase surface, the public API docs are live, and the
# SPA rankings route renders. Exits non-zero on the first failure count.
#
# Docs (koa-bugs e179f5d5, item 32f0ab42, fixed 2026-11-15): the pentest
# follow-up (item cc306888) blocked /docs, /openapi.json and friends in Caddy
# on 2026-08-20. /openapi.json is public again (Caddy change outside this
# repo, verified live before this fix shipped) and /docs-api now has a real
# static page in the SPA (frontend/src/routes/docs-api) instead of falling to
# the generic 404 shell. Both checks below assert they are live. The
# interactive Swagger UI at the API origin is still checked separately when
# BOTMARKET_API_ORIGIN is set (e.g. http://100.64.1.1:8251 from the tailnet).
#
# The FTS/perf checks import the API: they run with the project venv when it
# exists (on the server the system python3 lacks the deps and failed for that reason).
set -u

BASE="${1:-https://botmarket.bot}"
BASE="${BASE%/}"
FAILS=0

status_is() { # <name> <expected-http-code> <url>
  local name="$1" want="$2" url="$3" code
  code="$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$url" 2>/dev/null)" || true
  if [ "$code" != "$want" ]; then
    echo "FAIL  $name — $url returned HTTP ${code:-curl-error}, expected $want"
    FAILS=$((FAILS + 1))
    return
  fi
  echo "PASS  $name"
}

check() { # <name> <expected-substring-or-empty> <url>
  local name="$1" want="$2" url="$3"
  local body code
  body="$(curl -sf -m 10 -w '\n%{http_code}' "$url" 2>/dev/null)" || true
  code="$(printf '%s' "$body" | tail -n1)"
  body="$(printf '%s' "$body" | sed '$d')"
  if [ "$code" != "200" ]; then
    echo "FAIL  $name — $url returned HTTP ${code:-curl-error}"
    FAILS=$((FAILS + 1))
    return
  fi
  if [ -n "$want" ] && ! printf '%s' "$body" | grep -q "$want"; then
    echo "FAIL  $name — $url missing '$want'"
    FAILS=$((FAILS + 1))
    return
  fi
  echo "PASS  $name"
}

json_ok() { # <name> <url> — body must parse as JSON
  local name="$1" url="$2"
  local body code
  body="$(curl -sf -m 10 -w '\n%{http_code}' "$url" 2>/dev/null)" || true
  code="$(printf '%s' "$body" | tail -n1)"
  body="$(printf '%s' "$body" | sed '$d')"
  if [ "$code" != "200" ]; then
    echo "FAIL  $name — $url returned HTTP ${code:-curl-error}"
    FAILS=$((FAILS + 1))
    return
  fi
  if ! printf '%s' "$body" | python3 -c 'import json,sys; json.load(sys.stdin)' 2>/dev/null; then
    echo "FAIL  $name — $url did not return valid JSON"
    FAILS=$((FAILS + 1))
    return
  fi
  echo "PASS  $name"
}

echo "smoke-botmarket against $BASE"
check "home renders with theme"   "ks-theme"        "$BASE/"
json_ok "stats JSON"                                 "$BASE/v1/stats"
json_ok "health summary"                             "$BASE/v1/health/summary"
json_ok "public openapi.json"                        "$BASE/openapi.json"
check "public docs-api page"      "Generated from the live schema" "$BASE/docs-api"
if [ -n "${BOTMARKET_API_ORIGIN:-}" ]; then
  check "swagger on API origin"   "swagger"          "${BOTMARKET_API_ORIGIN%/}/docs-api"
fi
check "SPA rankings route"        "<"                "$BASE/rankings"
check "llms.txt documents submit" "/v1/submit"       "$BASE/llms.txt"

echo ""
echo "FTS + search latency (local DB)"
cd "$(dirname "$0")/.."
PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python
[ -x ../.venv/bin/python ] && PY=../.venv/bin/python   # Regla #26: venv en la raíz, cwd = backend/
if "$PY" -m api.scripts.verify_fts --check-latency --budget-ms 500 >/dev/null 2>&1; then
  echo "PASS  verify_fts (FTS integrity + search/stats <500ms)"
else
  echo "FAIL  verify_fts (FTS integrity + search/stats)"
  FAILS=$((FAILS + 1))
fi

echo ""
echo "Statistical SLA (p95<200ms / p99<500ms over 20 iterations)"
if "$PY" -m api.scripts.perf_audit --iterations 20 >/dev/null 2>&1; then
  echo "PASS  perf_audit (search/stats p95<200ms, p99<500ms)"
else
  echo "FAIL  perf_audit (p95/p99 SLA breach)"
  FAILS=$((FAILS + 1))
fi

if [ "$FAILS" -gt 0 ]; then
  echo "RESULT: FAIL ($FAILS check(s) failed)"
  exit 1
fi
echo "RESULT: PASS"
