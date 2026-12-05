#!/usr/bin/env bash
# Refresh every screenshot of the homepage (public/img/) from mifal's fake mode.
#
#   scripts/site-screenshots.sh [out-dir]     # default: public/img
#
# Builds the web UI, starts mifal on a throwaway home with a demo repo (acme/orbit: fake GitHub and fake agents,
# no network, no cost), brings the tickets into several states and saves light and dark shots at 1440 px and
# 390 px with Playwright (web/e2e/site-shots.ts). It never touches ~/.mifal or .sandbox*. See docs/site.md.
set -euo pipefail
. "$(dirname "$0")/_lib.sh"

case "${1:-}" in -h|--help) sed -n '2,8p' "$0"; exit 0 ;; esac
need uv; need npm; need node; need git
OUT="${1:-$REPO_ROOT/public/img}"
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd -P)"

cd "$REPO_ROOT/web"
[ -d node_modules ] || { log "installing web deps"; npm ci; }
log "installing the Playwright browser (a no-op when present)"
npx playwright install chromium
log "building the web UI"
npm run build
log "taking the screenshots into $OUT"
node e2e/site-shots.ts "$OUT"
ok "done: $(ls "$OUT" | wc -l | tr -d ' ') files in $OUT"
