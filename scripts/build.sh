#!/usr/bin/env bash
# Build the web UI into web/dist.
set -euo pipefail
. "$(dirname "$0")/_lib.sh"

need npm
[ -d "$REPO_ROOT/web/node_modules" ] || { log "installing web deps"; (cd "$REPO_ROOT/web" && npm ci); }
log "building web UI"
(cd "$REPO_ROOT/web" && npm run build)
[ -f "$REPO_ROOT/web/dist/index.html" ] || die "build finished but web/dist/index.html is missing"
ok "built web/dist"
