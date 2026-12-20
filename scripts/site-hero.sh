#!/usr/bin/env bash
# Film the homepage's idea-to-page video from mifal's fake mode: add a repo, write a ticket and sharpen it in the
# planner chat, design it in the studio, watch the build tickets run, approve what the brain learned, and end on the
# page that was built.
#
#   scripts/site-hero.sh [out-dir] [--theme dark|light] [--no-captions] [--keep-frames]
#
# Default out-dir: web/e2e/__video__. Writes idea-to-page-<theme>[-clean]-master.mov (ProRes, 2880x1620, for editing),
# .mp4 and .webm (1920x1080, for the web), -poster.jpg and -chapters.json. No network, no cost; never touches
# ~/.mifal or .sandbox*. The film's script is web/e2e/site-hero.ts. See docs/site.md.
set -euo pipefail
. "$(dirname "$0")/_lib.sh"

case "${1:-}" in -h|--help) sed -n '2,10p' "$0"; exit 0 ;; esac
need uv; need npm; need node; need git; need ffmpeg

cd "$REPO_ROOT/server"
[ -x .venv/bin/mifal ] || { log "installing server deps"; uv sync; }
cd "$REPO_ROOT/web"
[ -d node_modules ] || { log "installing web deps"; npm ci; }
log "installing the Playwright browser (a no-op when present)"
npx playwright install chromium
log "building the web UI"
npm run build
log "filming"
node e2e/site-hero.ts "$@"
ok "done"
