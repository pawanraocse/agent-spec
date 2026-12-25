#!/usr/bin/env bash
# H-002: every gate in one run — pytest, the selftest, reference lint, tsc, vitest and the
# UI gzip budget. CI runs the same script, so a green local run means a green CI run.
#   bin/agent-spec-check-all.sh            all gates
#   SKIP_UI=1 bin/agent-spec-check-all.sh  Python gates only (no Node on this machine)
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
fail=0
step() {
  local name="$1"; shift
  if [ -n "${CI:-}" ]; then
    # CI streams each gate live, so a job killed mid-gate still shows how far it got.
    echo "  ..   $name"
    if "$@" 2>&1 | sed 's/^/       /'; then
      echo "  ok   $name"
    else
      echo "  FAIL $name"
      fail=$((fail + 1))
    fi
    return
  fi
  local log
  log="$(mktemp)"
  if "$@" >"$log" 2>&1; then
    echo "  ok   $name"
  else
    echo "  FAIL $name"
    tail -40 "$log" | sed 's/^/       /'
    fail=$((fail + 1))
  fi
  rm -f "$log"
}

echo "== agent-spec check-all"
# faulthandler_timeout: a test stuck for 5 minutes dumps every thread's stack instead of hanging silently.
step "pytest"        python3 -m pytest ${CI:+-v} -q -o faulthandler_timeout=300 tests
step "selftest"      bash bin/agent-spec-selftest.sh
step "lint-refs"     python3 bin/agent-spec-lint-refs.py --strict
step "project copy"  bash -c 'rc=0; for p in aspec_platform aspec_memory graphify-cli.py; do [ ! -e ".agent-spec/bin/$p" ] || diff -rq --exclude=__pycache__ --exclude=.ui-src-tree "bin/$p" ".agent-spec/bin/$p" || rc=1; done; exit $rc'
if [ "${SKIP_UI:-0}" != "1" ]; then
  if [ ! -d ui-src/node_modules ]; then
    step "npm ci"    bash -c 'cd ui-src && npm ci --no-audit --no-fund'
  fi
  step "tsc"           bash -c 'cd ui-src && npx tsc --noEmit -p .'
  step "vitest"        bash -c 'cd ui-src && npx vitest run'
  step "build+budget"  bash -c 'cd ui-src && npm run -s build'
fi
if [ "$fail" -eq 0 ]; then
  echo "All gates green."
else
  echo "$fail gate(s) failed."
fi
exit "$fail"
