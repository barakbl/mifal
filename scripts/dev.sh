#!/usr/bin/env bash
# Run backend (8765, --reload) + Vite dev server (5173) against .sandbox/.
set -euo pipefail
. "$(dirname "$0")/_lib.sh"

need uv; need npm
SANDBOX="$REPO_ROOT/.sandbox"
API_PORT=8765
mkdir -p "$SANDBOX"

if [ ! -d "$SANDBOX/.mifal" ]; then
  log "initialising sandbox project at $SANDBOX"
  (cd "$REPO_ROOT/server" && uv run mifal init --project "$SANDBOX")
fi
[ -d "$REPO_ROOT/web/node_modules" ] || (log "installing web deps"; cd "$REPO_ROOT/web" && npm install)

PIDS=()
cleanup() {
  trap - INT TERM EXIT
  log "shutting down"
  for pid in "${PIDS[@]:-}"; do
    [ -n "$pid" ] && kill -TERM "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

# prefix <label> <color>: tag each output line
prefix() { local l="$1" c="$2"; while IFS= read -r line; do printf '%s[%s]%s %s\n' "$c" "$l" "$C_RESET" "$line"; done; }

# Run each service in its own process group (set -m) so we can kill the whole tree.
set -m
( cd "$REPO_ROOT/server" && exec uv run mifal ui --project "$SANDBOX" --no-open --port "$API_PORT" --reload 2>&1 ) | prefix api "$C_YELLOW" &
PIDS+=($!)
( cd "$REPO_ROOT/web" && exec npm run dev 2>&1 ) | prefix web "$C_GREEN" &
PIDS+=($!)
set +m

printf '\n  %sWeb (dev):%s  http://localhost:5173\n  %sAPI:%s        http://127.0.0.1:%s/api/health\n  %sProject:%s    %s\n  %sCtrl+C to stop%s\n\n' \
  "$C_BOLD" "$C_RESET" "$C_BOLD" "$C_RESET" "$API_PORT" "$C_BOLD" "$C_RESET" "$SANDBOX" "$C_DIM" "$C_RESET"
wait
