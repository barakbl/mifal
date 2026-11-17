#!/usr/bin/env bash
# Install mifal into a project: scripts/install-local.sh <project-dir>
set -euo pipefail
. "$(dirname "$0")/_lib.sh"

[ $# -eq 1 ] || die "usage: $0 <project-dir>"
need uv; need rsync
mkdir -p "$1"
PROJECT="$(cd "$1" && pwd)"
CORE="$PROJECT/.mifal/.core"

"$REPO_ROOT/scripts/build.sh"

log "copying web build -> $CORE/web"
mkdir -p "$CORE/web" "$CORE/server"
rsync -a --delete "$REPO_ROOT/web/dist/" "$CORE/web/"

log "copying server source -> $CORE/server"
rsync -a --delete \
  --exclude '.venv' --exclude '__pycache__' --exclude '.pytest_cache' --exclude '*.pyc' \
  --exclude '.ruff_cache' --exclude '.mypy_cache' --exclude 'tests' \
  "$REPO_ROOT/server/" "$CORE/server/"

log "initialising project"
uv run --project "$CORE/server" mifal init --project "$PROJECT"

ok "installed mifal into $PROJECT"
printf '\n  Start it with:\n    %suv run --project %s/.mifal/.core/server mifal ui --project %s%s\n\n' \
  "$C_BOLD" "$PROJECT" "$PROJECT" "$C_RESET"
