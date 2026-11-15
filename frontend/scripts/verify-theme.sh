#!/usr/bin/env bash
# verify-theme.sh — zero-hex gate for botmarket-v3 (F1 cascadeo).
# Usage: npm run verify:theme   (or ./scripts/verify-theme.sh)
# Description: wraps the canon guard koa/07_tools/koa-base/bin/verify-theme.py
# (contract: koa-base/patterns/_theme.md) with SCAN_ROOTS pointed at this repo's
# src/ and static/. Runs in --strict mode: exit 1 on any hardcoded hex in
# theme-critical props or any var(--foo, #hex) anti-pattern.
# Token definitions in static/botmarket.css are allowed (palette source-of-truth).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CANON="${KOA_VERIFY_THEME:-koa/07_tools/koa-base/bin/verify-theme.py}"

if [ ! -f "$CANON" ]; then
	echo "verify-theme: canon script not found at $CANON" >&2
	echo "set KOA_VERIFY_THEME to the koa-base verify-theme.py path" >&2
	exit 2
fi

REPO_ROOT="$REPO_ROOT" CANON="$CANON" python3 - <<'PY'
import importlib.util
import os
import sys
from pathlib import Path

canon = os.environ["CANON"]
repo = Path(os.environ["REPO_ROOT"])

spec = importlib.util.spec_from_file_location("verify_theme", canon)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

mod.SCAN_ROOTS = [repo / "src", repo / "static"]
mod.ALLOW_HEX_FILES = mod.ALLOW_HEX_FILES | {"botmarket.css"}

sys.argv = ["verify-theme.py", "--strict"]
sys.exit(mod.main())
PY
