#!/usr/bin/env bash
# mifal check: run the project's linter.
# Prints a JSON result on stdout: {"status": "pass"|"fail", "summary": "...", "details": {...}, "category"?: "environment"}
# Environment: MIFAL_LINT_CMD overrides auto-detection of the command.
# The runner is detected by lockfile: uv.lock -> uv run, poetry.lock -> poetry run, pnpm-lock.yaml -> pnpm,
# yarn.lock -> yarn, otherwise npm / plain tools.

set -u

emit() {
  python3 - "$1" "$2" "$3" "$4" "${5:-}" <<'PY'
import json, sys
status, summary, command, output, category = sys.argv[1:6]
result = {
    "status": status,
    "summary": summary,
    "details": {"command": command, "output_tail": output[-4000:]},
}
if category:
    result["category"] = category
print(json.dumps(result))
PY
}

pm=npm
if [ -f pnpm-lock.yaml ]; then pm=pnpm; elif [ -f yarn.lock ]; then pm=yarn; fi
py=""
if [ -f uv.lock ]; then py="uv run "; elif [ -f poetry.lock ]; then py="poetry run "; fi

if [ -n "${MIFAL_LINT_CMD:-}" ]; then
  cmd="$MIFAL_LINT_CMD"
elif [ -f package.json ] && grep -q '"lint"' package.json; then
  if [ "$pm" = npm ]; then cmd="npm run lint --silent"; else cmd="$pm run lint"; fi
elif [ -f ruff.toml ] || { [ -f pyproject.toml ] && grep -q '\[tool.ruff' pyproject.toml; }; then
  cmd="${py}ruff check ."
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
elif [ "$code" -eq 127 ]; then
  emit "fail" "Command not found (is the tool installed?)" "$cmd" "$output" "environment"
else
  emit "fail" "Lint errors (exit code $code)" "$cmd" "$output"
fi
exit 0
