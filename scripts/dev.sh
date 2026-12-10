#!/usr/bin/env bash
# Run backend (8765, --reload) + Vite dev server (5173) against a dev home (never ~/.mifal).
#
#   scripts/dev.sh                    # MIFAL_HOME=.sandbox-home, repo = .sandbox (or $MIFAL_PROJECT)
#   MIFAL_PROJECT=~/dev/foo scripts/dev.sh
#   scripts/dev.sh --fake             # MIFAL_HOME=.sandbox-fake-home, two fake repos (.sandbox-fake,
#                                     # .sandbox-fake-2): fake GitHub (10 issues each) + fake agents,
#                                     # no network, no Claude calls
#   scripts/dev.sh --home DIR         # an existing home as-is (registers nothing): its repos, REAL agents
#                                     # ~/.mifal is refused (use `mifal service`, docs/service.md) unless --allow-real-home
set -euo pipefail
. "$(dirname "$0")/_lib.sh"

need uv; need npm
FAKE=0
HOME_DIR=""
ALLOW_REAL=0
while [ $# -gt 0 ]; do
  case "$1" in
    --fake) FAKE=1 ;;
    --allow-real-home) ALLOW_REAL=1 ;;
    --home) [ $# -ge 2 ] || die "--home needs a directory"; HOME_DIR="$2"; shift ;;
    --home=*) HOME_DIR="${1#--home=}" ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) die "unknown argument: $1 (try --help)" ;;
  esac
  shift
done
[ -z "$HOME_DIR" ] || [ "$FAKE" = 0 ] || die "--home and --fake can't be combined"

API_PORT=8765
if [ -n "$HOME_DIR" ]; then
  [ -d "$HOME_DIR" ] || die "no such home: $HOME_DIR"
  MIFAL_HOME="$(cd "$HOME_DIR" && pwd -P)"
  export MIFAL_HOME
elif [ "$FAKE" = 1 ]; then
  export MIFAL_HOME="$REPO_ROOT/.sandbox-fake-home"
else
  export MIFAL_HOME="$REPO_ROOT/.sandbox-home"
  SANDBOX="${MIFAL_PROJECT:-$REPO_ROOT/.sandbox}"
  mkdir -p "$SANDBOX"
  SANDBOX="$(cd "$SANDBOX" && pwd -P)"
fi

# The real home is served by `mifal service`, not by a --reload dev server (restarts kill runs, no self-update).
# MIFAL_REAL_HOME overrides ~/.mifal (tests).
REAL_HOME="${MIFAL_REAL_HOME:-$HOME/.mifal}"
if [ -d "$REAL_HOME" ]; then REAL_HOME="$(cd "$REAL_HOME" && pwd -P)"; fi
if [ "$ALLOW_REAL" = 0 ] && [ "$MIFAL_HOME" = "$REAL_HOME" ]; then
  die "$MIFAL_HOME is your real mifal home. Run it with \`mifal service install\` (see docs/service.md), not with dev.sh --reload. To use it here anyway: --allow-real-home"
fi
mkdir -p "$MIFAL_HOME"
mifal() { (cd "$REPO_ROOT/server" && uv run mifal "$@"); }

# Whether `mifal repo list` has a repo at exactly this path (the last column; `.sandbox-fake` must not match
# `.sandbox-fake-2`).
is_registered() {
  local path="$1" line
  while IFS= read -r line; do
    case "$line" in *"  $path") return 0 ;; esac
  done < <(mifal repo list)
  return 1
}

# Register a repo in $MIFAL_HOME unless it is already there (matched by path).
register_repo() {
  local path="$1" id="${2:-}"
  if is_registered "$path"; then return 0; fi
  log "registering $path"
  if [ -n "$id" ]; then mifal repo add "$path" --id "$id" --no-explore; else mifal repo add "$path" --no-explore; fi
}

# Create a fake project: a git repo with a tiny sample app and its own bare origin.
#   make_fake_project <dir> <origin.git>
make_fake_project() {
  local dir="$1" origin="$2"
  need git
  log "creating fake project at $dir"
  mkdir -p "$dir"
  if [ ! -d "$dir/.git" ]; then
    git -C "$dir" init -q -b main
    printf '# widgets\n\nA tiny sample app used by `scripts/dev.sh --fake`.\n' > "$dir/README.md"
    cat > "$dir/package.json" <<'JSON'
{
  "name": "widgets",
  "version": "0.1.0",
  "private": true,
  "scripts": {
    "test": "node -e \"process.exit(0)\""
  }
}
JSON
    printf 'node_modules/\n.mifal/runtime/\n.mifal/mifal.db*\n' > "$dir/.gitignore"
    git -C "$dir" add -A
    git -C "$dir" -c user.name=mifal -c user.email=mifal@example.invalid commit -q -m "Initial commit"
  fi
  [ -d "$origin" ] || git init -q --bare -b main "$origin"
  git -C "$dir" remote get-url origin >/dev/null 2>&1 || git -C "$dir" remote add origin "$origin"
  git -C "$dir" push -q -u origin main
}

# Seed ~10 realistic issues in the FakeGitHubState shape (runtime/ports.py).
seed_fake_github() {
  local state="$1" owner="$2" name="$3"
  mkdir -p "$(dirname "$state")"
  python3 - "$state" "$owner" "$name" <<'PY'
import json, sys

issues = [
    ("Add a search box to the widget list", "Users with hundreds of widgets cannot find one. Add a text input above the list that filters by name as you type.\n\n- case-insensitive\n- keeps the filter in the URL (`?q=`)\n- shows an empty state when nothing matches", ["enhancement", "ui"]),
    ("Crash when widget name contains an emoji", "Creating a widget named `rocket 🚀` throws `RangeError: Invalid string length` in the slugify helper.\n\nExpected: the name is stored as is and the slug drops the emoji.", ["bug"]),
    ("Dark mode: card borders disappear", "In dark theme the widget card border has the same colour as the background, so cards look like floating text.", ["bug", "ui"]),
    ("Paginate the /widgets endpoint", "`GET /widgets` returns every widget. Add `limit` (default 50, max 200) and `cursor` params and return `next_cursor`.", ["enhancement", "api"]),
    ("Document how to run the tests", "The README says nothing about tests. Add a short Development section: install, test, lint.", ["documentation", "good first issue"]),
    ("Rate-limit the login endpoint", "An attacker can brute-force passwords. Limit to 5 attempts per minute per IP and return 429 with a `Retry-After` header.", ["security"]),
    ("Export widgets as CSV", "Add an Export button that downloads the current (filtered) list as `widgets.csv` with columns id, name, created_at.", ["enhancement"]),
    ("Flaky test: widget ordering", "`widgets sorts by created_at` fails about 1 in 20 runs because two fixtures share a timestamp. Make the order deterministic.", ["bug", "tests"]),
    ("Upgrade to Node 22", "CI still runs Node 18, which is end of life. Bump the engines field and CI matrix, fix anything that breaks.", ["chore"]),
    ("Keyboard navigation for the widget grid", "The grid is mouse-only. Arrow keys should move focus between cards, Enter opens the details, Escape closes them.", ["accessibility", "ui"]),
    ("Investigate the flaky payments provider [fake:research]", "Charges to the payments provider time out now and then. Find out what its documented timeouts and retry guidance are and decide how we should call it.", ["bug"]),
    ("Pick a date format for exports [fake:ask]", "Exports show dates in several formats. Choose one and use it everywhere.", ["enhancement"]),
    ("Remove the unused legacy exporter [fake:noop]", "Check whether the legacy exporter is still referenced anywhere and remove it if so.", ["chore"]),
]
colors = {"enhancement": "a2eeef", "bug": "d73a4a", "ui": "c2e0c6", "api": "bfd4f2", "documentation": "0075ca",
          "good first issue": "7057ff", "security": "b60205", "tests": "fbca04", "chore": "ededed",
          "accessibility": "5319e7"}
authors = ["alice", "bob", "carol", "dave"]
owner, name = sys.argv[2], sys.argv[3]
slug = f"{owner}/{name}"
repo = {"owner": owner, "name": name, "default_branch": "main", "viewer_login": "mifal-bot",
        "url": f"https://github.com/{slug}"}
out = {
    "repo": repo,
    "issues": [
        {
            "number": i, "title": title, "body": body, "state": "open",
            "url": f"https://github.com/{slug}/issues/{i}",
            "author": authors[i % len(authors)], "labels": labels, "assignees": [],
            "comments_count": 0,
            "created_at": f"2026-11-{9 + i:02d}T09:{i:02d}:00Z", "updated_at": f"2026-11-{9 + i:02d}T09:{i:02d}:00Z",
            "comments": [],
        }
        for i, (title, body, labels) in enumerate(issues, start=1)
    ],
    "labels": colors,
    "prs": [], "reviews": {}, "review_comments": {}, "next_id": 1000, "calls": [],
    # "Export widgets as CSV" (#7) is blocked by "Add a search box to the widget list" (#1)
    "blocked_by": {"7": [1]},
}
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    json.dump(out, fh, indent=2)
PY
}

if [ "$FAKE" = 1 ]; then
  # Fake GitHub state is per repo (<repo>/.mifal/runtime/fake-github.json, the default when MIFAL_FAKE_GITHUB is unset).
  fake_repo() {
    local dir="$1" origin="$2" owner="$3" name="$4" id="$5"
    [ -d "$dir/.git" ] || make_fake_project "$dir" "$origin"
    dir="$(cd "$dir" && pwd -P)"
    local state="$dir/.mifal/runtime/fake-github.json"
    [ -f "$state" ] || { log "seeding fake GitHub issues for $owner/$name"; seed_fake_github "$state" "$owner" "$name"; }
    register_repo "$dir" "$id"
  }
  fake_repo "$REPO_ROOT/.sandbox-fake" "$REPO_ROOT/.sandbox-fake-origin.git" acme widgets widgets
  fake_repo "$REPO_ROOT/.sandbox-fake-2" "$REPO_ROOT/.sandbox-fake-2-origin.git" globex gadgets gadgets
  export MIFAL_FAKE=1 MIFAL_POLL_INTERVAL_S=2
  PROJECTS="$REPO_ROOT/.sandbox-fake, $REPO_ROOT/.sandbox-fake-2"
  log "fake mode: no network, no Claude calls (delete .sandbox-fake*, .sandbox-fake-home to start over)"
elif [ -n "$HOME_DIR" ]; then
  PROJECTS="(registered in $MIFAL_HOME)"
  warn "using $MIFAL_HOME as-is: real GitHub + real Claude agents for issues moved to Ready"
else
  register_repo "$SANDBOX"
  PROJECTS="$SANDBOX"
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
( cd "$REPO_ROOT/server" && exec uv run mifal serve --no-open --port "$API_PORT" --reload 2>&1 ) | prefix api "$C_YELLOW" &
PIDS+=($!)
( cd "$REPO_ROOT/web" && exec npm run dev 2>&1 ) | prefix web "$C_GREEN" &
PIDS+=($!)
set +m

printf '\n  %sWeb (dev):%s  http://localhost:5173\n  %sAPI:%s        http://127.0.0.1:%s/api/health\n  %sHome:%s       %s\n  %sRepos:%s      %s\n  %sCtrl+C to stop%s\n\n' \
  "$C_BOLD" "$C_RESET" "$C_BOLD" "$C_RESET" "$API_PORT" "$C_BOLD" "$C_RESET" "$MIFAL_HOME" "$C_BOLD" "$C_RESET" "$PROJECTS" "$C_DIM" "$C_RESET"
wait
