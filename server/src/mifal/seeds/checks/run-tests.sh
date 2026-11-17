#!/usr/bin/env bash
# mifal check: run the project's test suite.
# Prints a JSON result on stdout: {"status": "pass"|"fail", "summary": "...", "details": {...}}
# Environment: MIFAL_TEST_CMD overrides auto-detection of the command.

set -u

emit() {
  python3 - "$1" "$2" "$3" "$4" <<'PY'
import json, sys
status, summary, command, output = sys.argv[1:5]
print(json.dumps({
    "status": status,
    "summary": summary,
    "details": {"command": command, "output_tail": output[-4000:]},
}))
PY
}

if [ -n "${MIFAL_TEST_CMD:-}" ]; then
  cmd="$MIFAL_TEST_CMD"
elif [ -f package.json ] && grep -q '"test"' package.json; then
  cmd="npm test --silent"
elif [ -f pyproject.toml ] || [ -f pytest.ini ] || [ -f setup.cfg ]; then
  cmd="python3 -m pytest -q"
elif [ -f go.mod ]; then
  cmd="go test ./..."
elif [ -f Cargo.toml ]; then
  cmd="cargo test --quiet"
elif [ -f Makefile ] && grep -q "^test:" Makefile; then
  cmd="make test"
else
  emit "pass" "No test command detected; nothing to run" "" ""
  exit 0
fi

output="$(bash -c "$cmd" 2>&1)"
code=$?

if [ "$code" -eq 0 ]; then
  emit "pass" "Tests passed" "$cmd" "$output"
else
  emit "fail" "Tests failed (exit code $code)" "$cmd" "$output"
fi
exit 0
