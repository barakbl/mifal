#!/usr/bin/env bash
# mifal check: run the project's linter.
# Prints a JSON result on stdout: {"status": "pass"|"fail", "summary": "...", "details": {...}}
# Environment: MIFAL_LINT_CMD overrides auto-detection of the command.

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

if [ -n "${MIFAL_LINT_CMD:-}" ]; then
  cmd="$MIFAL_LINT_CMD"
elif [ -f package.json ] && grep -q '"lint"' package.json; then
  cmd="npm run lint --silent"
elif [ -f ruff.toml ] || { [ -f pyproject.toml ] && grep -q '\[tool.ruff' pyproject.toml; }; then
  cmd="ruff check ."
elif [ -f go.mod ]; then
  cmd="go vet ./..."
elif [ -f Cargo.toml ]; then
  cmd="cargo clippy --quiet -- -D warnings"
elif [ -f Makefile ] && grep -q "^lint:" Makefile; then
  cmd="make lint"
else
  emit "pass" "No linter detected; nothing to run" "" ""
  exit 0
fi

output="$(bash -c "$cmd" 2>&1)"
code=$?

if [ "$code" -eq 0 ]; then
  emit "pass" "Lint clean" "$cmd" "$output"
else
  emit "fail" "Lint errors (exit code $code)" "$cmd" "$output"
fi
exit 0
