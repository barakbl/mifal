#!/usr/bin/env bash
# Regenerate public/agents/cli.md from the CLI's own help (never edit that file by hand).
#
#   scripts/agent-docs.sh
#
# server/tests/test_site_agents.py fails when the committed file differs from this output.
set -euo pipefail
. "$(dirname "$0")/_lib.sh"

need uv
HOME_DIR="$(mktemp -d)"
trap 'rm -rf "$HOME_DIR"' EXIT
# A scratch home, so the output cannot depend on the real ~/.mifal.
MIFAL_HOME="$HOME_DIR" uv run --project "$REPO_ROOT/server" mifal help --all --markdown > "$REPO_ROOT/public/agents/cli.md"
ok "wrote public/agents/cli.md"
