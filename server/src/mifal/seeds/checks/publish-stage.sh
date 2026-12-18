#!/usr/bin/env bash
# mifal check: copy the staged files of the publish into <dir>/<target>/ of the worktree (or remove that folder) and commit.
# Prints a JSON result on stdout: {"status": "pass"|"fail", "summary": "...", "details": {...}, "category"?: "environment"}
# The work is in mifal's own code (python -m mifal.publish); MIFAL_PYTHON is the interpreter mifal runs on.

set -u

[ -n "${MIFAL_WORKTREE:-}" ] && cd "$MIFAL_WORKTREE"

py="${MIFAL_PYTHON:-python3}"
if ! "$py" -c 'import mifal' >/dev/null 2>&1; then
  printf '%s\n' '{"status": "fail", "category": "environment", "summary": "mifal is not importable from the check (set MIFAL_PYTHON)"}'
  exit 0
fi
exec "$py" -m mifal.publish
