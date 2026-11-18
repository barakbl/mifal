#!/usr/bin/env bash
# Live smoke test: run ONE real issue end to end (real GitHub, real Claude) in a playground clone.
#
#   scripts/smoke-live.sh [clone-dir] [issue-number]
#
# Needs the clone registered in mifal (scripts/make-playground.sh does that). Defaults: clone ~/dev/mifal-playground, the oldest open issue without a mifal:* label.
# Env: SMOKE_TIMEOUT_S (default 1800) caps the run. Costs real money (the run budget is $5).
# Exits non-zero if the run fails, times out, or no PR appears.
set -euo pipefail
. "$(dirname "$0")/_lib.sh"

CLONE="${1:-$HOME/dev/mifal-playground}"
ISSUE="${2:-}"
TIMEOUT_S="${SMOKE_TIMEOUT_S:-1800}"

need gh; need uv; need python3
[ -d "$CLONE/.mifal" ] || die "$CLONE has no .mifal folder (run scripts/make-playground.sh first)"
gh auth status >/dev/null 2>&1 || die "gh is not authenticated"
cd "$CLONE"
MIFAL=(uv run --project "$REPO_ROOT/server" mifal)
CLONE="$(cd "$CLONE" && pwd -P)"
# Find the repo id registered for this clone (mifal repo list: ID NAME STATE GITHUB PATH).
REPO_ID="$("${MIFAL[@]}" repo list | awk -v p="$CLONE" 'NR>1 && $NF==p {print $1; exit}')"
[ -n "$REPO_ID" ] || die "$CLONE is not registered in mifal (run: mifal repo add $CLONE --no-explore)"

# Portable timeout: GNU timeout, gtimeout (brew coreutils), or a python fallback.
run_with_timeout() {
  local secs="$1"; shift
  if command -v timeout >/dev/null 2>&1; then timeout "$secs" "$@"
  elif command -v gtimeout >/dev/null 2>&1; then gtimeout "$secs" "$@"
  else python3 - "$secs" "$@" <<'PY'
import subprocess, sys
secs, cmd = int(sys.argv[1]), sys.argv[2:]
try:
    sys.exit(subprocess.run(cmd, timeout=secs).returncode)
except subprocess.TimeoutExpired:
    sys.exit(124)
PY
  fi
}

# 1. make `default` the active factory (the engine reads settings.active_factory from the DB).
log "activating factory: default"
DB="$CLONE/.mifal/mifal.db"
python3 - "$DB" <<'PY'
import json, sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute("INSERT OR REPLACE INTO settings(key, value_json) VALUES ('active_factory', ?)", (json.dumps("default"),))
con.commit()
PY

# 2. pick an issue and label it ready.
if [ -z "$ISSUE" ]; then
  ISSUE="$(gh issue list --state open --limit 50 --json number,labels \
    --jq '[.[] | select(all(.labels[]?; (.name | startswith("mifal:") | not)))] | sort_by(.number) | .[0].number // empty')"
fi
[ -n "$ISSUE" ] || die "no open issue without a mifal:* label; pass an issue number"
gh label create "mifal:ready" --color 0e8a16 --force >/dev/null 2>&1 || true
log "labelling issue #$ISSUE with mifal:ready"
gh issue edit "$ISSUE" --add-label "mifal:ready" >/dev/null

# 3. run the queue once.
log "running: mifal run --repo $REPO_ID --once (timeout ${TIMEOUT_S}s)"
STATUS=0
run_with_timeout "$TIMEOUT_S" "${MIFAL[@]}" run --repo "$REPO_ID" --once || STATUS=$?
[ "$STATUS" -ne 124 ] || { err "timed out after ${TIMEOUT_S}s"; }

# 4. report.
RUN_DIR="$(ls -d "$CLONE/.mifal/runtime/$ISSUE/runs/"* 2>/dev/null | sort -V | tail -n 1 || true)"
PR_URL="$(gh pr list --head "mifal/issue-$ISSUE" --state all --json url --jq '.[0].url // empty' 2>/dev/null || true)"
RUN_STATUS=""
if [ -n "$RUN_DIR" ] && [ -f "$RUN_DIR/run.json" ]; then
  RUN_STATUS="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("status",""))' "$RUN_DIR/run.json")"
fi
printf '\n  %sIssue:%s    #%s\n  %sRun dir:%s  %s\n  %sStatus:%s   %s\n  %sPR:%s       %s\n\n' \
  "$C_BOLD" "$C_RESET" "$ISSUE" "$C_BOLD" "$C_RESET" "${RUN_DIR:-none}" \
  "$C_BOLD" "$C_RESET" "${RUN_STATUS:-unknown}" "$C_BOLD" "$C_RESET" "${PR_URL:-none}"

[ "$STATUS" -eq 0 ] || die "mifal run exited with status $STATUS"
[ "$RUN_STATUS" = "succeeded" ] || die "run did not succeed (status: ${RUN_STATUS:-unknown}); inspect $RUN_DIR"
[ -n "$PR_URL" ] || die "run succeeded but no PR found for branch mifal/issue-$ISSUE"
ok "smoke test passed: $PR_URL"
