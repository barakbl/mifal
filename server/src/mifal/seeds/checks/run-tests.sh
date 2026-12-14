#!/usr/bin/env bash
# mifal check: run the project's test suite.
# Prints a JSON result on stdout: {"status": "pass"|"fail", "summary": "...", "details": {...}, "category"?: "environment"}
# Environment: MIFAL_TEST_CMD overrides auto-detection of the command. With the repo setting "Local tests: near the change"
# mifal sets it to the repo test command narrowed to the tests near the change (CI runs the full suite).
# Also set by mifal for every check of a run (a script may use them to run less; this one still runs everything):
#   MIFAL_BASE_SHA       the run's base commit (for a stacked run, the commit it is stacked on)
#   MIFAL_CHANGED_FILES  path of a file listing the files that differ from that base, committed or not, one per line
#   MIFAL_SELECTED_TESTS path of a file listing the test files the test map selected, one per line (unset: run everything).
#                        Only the pytest command this script detects itself runs just those files; any other command ignores it.
# Neither of the first two is set when the check runs as a baseline on the base commit itself: a script that reads them runs everything.
# MIFAL_JUNIT_FILE: where to write a JUnit report; pytest commands get --junitxml (via PYTEST_ADDOPTS)
# The runner is detected by lockfile: uv.lock -> uv run, poetry.lock -> poetry run, pnpm-lock.yaml -> pnpm,
# yarn.lock -> yarn, otherwise npm / plain tools.

set -u

emit() {
  # the output can be megabytes: never pass it as an argument (python3 would fail with "Argument list too long").
  # Cap it to its last 20000 bytes and hand it over in a file.
  local tmp; tmp="$(mktemp)"
  printf '%s' "$4" | tail -c 20000 > "$tmp"
  python3 - "$1" "$2" "$3" "$tmp" "${5:-}" <<'PY'
import json, sys
status, summary, command, path, category = sys.argv[1:6]
with open(path, "rb") as f:
    output = f.read().decode("utf-8", "replace")
result = {
    "status": status,
    "summary": summary,
    "details": {"command": command, "output_tail": output[-4000:]},
}
if category:
    result["category"] = category
print(json.dumps(result))
PY
  rm -f "$tmp"
}

pm=npm
if [ -f pnpm-lock.yaml ]; then pm=pnpm; elif [ -f yarn.lock ]; then pm=yarn; fi
py=""
if [ -f uv.lock ]; then py="uv run "; elif [ -f poetry.lock ]; then py="poetry run "; fi

if [ -n "${MIFAL_TEST_CMD:-}" ]; then
  cmd="$MIFAL_TEST_CMD"
elif [ -f package.json ] && grep -q '"test"' package.json; then
  if [ "$pm" = npm ]; then cmd="npm test --silent"; else cmd="$pm test"; fi
  # MIFAL_REPORTER_ARGS: mifal's vitest/jest reporter flags, set when package.json's test script runs one of them
  if [ -n "${MIFAL_REPORTER_ARGS:-}" ]; then
    if [ "$pm" = yarn ]; then cmd="$cmd $MIFAL_REPORTER_ARGS"; else cmd="$cmd -- $MIFAL_REPORTER_ARGS"; fi
  fi
elif [ -f pyproject.toml ] || [ -f pytest.ini ] || [ -f setup.cfg ]; then
  if [ -n "$py" ]; then cmd="${py}pytest -q"; else cmd="python3 -m pytest -q"; fi
  if [ -n "${MIFAL_SELECTED_TESTS:-}" ] && [ -s "$MIFAL_SELECTED_TESTS" ]; then
    while IFS= read -r t; do
      [ -n "$t" ] && cmd="$cmd $(printf '%q' "$t")"
    done < "$MIFAL_SELECTED_TESTS"
  fi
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

# mifal asks for a JUnit report (MIFAL_JUNIT_FILE) so it can tell which tests fail; pytest writes one through its env.
if [ -n "${MIFAL_JUNIT_FILE:-}" ] && printf '%s' "$cmd" | grep -q pytest; then
  export PYTEST_ADDOPTS="${PYTEST_ADDOPTS:-} --junitxml=\"$MIFAL_JUNIT_FILE\""
fi

output="$(bash -c "$cmd" 2>&1)"
code=$?

if [ "$code" -eq 0 ]; then
  emit "pass" "Tests passed" "$cmd" "$output"
elif [ "$code" -eq 127 ]; then
  emit "fail" "Command not found (is the tool installed?)" "$cmd" "$output" "environment"
else
  emit "fail" "Tests failed (exit code $code)" "$cmd" "$output"
fi
exit 0
