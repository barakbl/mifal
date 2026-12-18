#!/usr/bin/env bash
# mifal check: the deterministic path guard of the publish workflow: the diff may touch nothing outside <dir>/<target>/.
# Prints a JSON result on stdout: {"status": "pass"|"fail", "summary": "...", "details": {...}, "category"?: "environment"}
# The work is in mifal's own code (python -m mifal.publish_guard); MIFAL_PYTHON is the interpreter mifal runs on.

set -u

[ -n "${MIFAL_WORKTREE:-}" ] && cd "$MIFAL_WORKTREE"

py="${MIFAL_PYTHON:-python3}"
if ! "$py" -c 'import mifal' >/dev/null 2>&1; then
  printf '%s\n' '{"status": "fail", "category": "environment", "summary": "mifal is not importable from the check (set MIFAL_PYTHON)"}'
  exit 0
fi
exec "$py" -m mifal.publish_guard
