#!/usr/bin/env bash
# Run backend (8765, --reload) + Vite dev server (5173) against a dev project.
#
#   scripts/dev.sh                    # project = .sandbox (or $MIFAL_PROJECT)
#   MIFAL_PROJECT=~/dev/foo scripts/dev.sh
#   scripts/dev.sh --fake             # project = .sandbox-fake: fake GitHub (10 issues) + fake agents,
#                                     # no network, no Claude calls
set -euo pipefail
. "$(dirname "$0")/_lib.sh"

need uv; need npm
FAKE=0
for arg in "$@"; do
  case "$arg" in
    --fake) FAKE=1 ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) die "unknown argument: $arg (try --help)" ;;
  esac
done

API_PORT=8765
if [ "$FAKE" = 1 ]; then
  SANDBOX="$REPO_ROOT/.sandbox-fake"
else
  SANDBOX="${MIFAL_PROJECT:-$REPO_ROOT/.sandbox}"
fi
mkdir -p "$SANDBOX"
SANDBOX="$(cd "$SANDBOX" && pwd)"

# Create the fake project: a git repo with a tiny sample app, a bare origin, and `mifal init`.
make_fake_project() {
  local origin="$REPO_ROOT/.sandbox-fake-origin.git"
  need git
  log "creating fake project at $SANDBOX"
  if [ ! -d "$SANDBOX/.git" ]; then
    git -C "$SANDBOX" init -q -b main
    printf '# widgets\n\nA tiny sample app used by `scripts/dev.sh --fake`.\n' > "$SANDBOX/README.md"
    cat > "$SANDBOX/package.json" <<'JSON'
{
  "name": "widgets",
  "version": "0.1.0",
  "private": true,
  "scripts": {
    "test": "node -e \"process.exit(0)\""
  }
}
JSON
    printf 'node_modules/\n' > "$SANDBOX/.gitignore"
    git -C "$SANDBOX" add -A
    git -C "$SANDBOX" -c user.name=mifal -c user.email=mifal@example.invalid commit -q -m "Initial commit"
  fi
  if [ ! -d "$origin" ]; then
    git init -q --bare -b main "$origin"
  fi
  git -C "$SANDBOX" remote get-url origin >/dev/null 2>&1 || git -C "$SANDBOX" remote add origin "$origin"
  git -C "$SANDBOX" push -q -u origin main
  (cd "$REPO_ROOT/server" && uv run mifal init --project "$SANDBOX")
}

# Seed ~10 realistic issues in the FakeGitHubState shape (runtime/ports.py).
seed_fake_github() {
  local state="$1"
  mkdir -p "$(dirname "$state")"
  python3 - "$state" <<'PY'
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
]
colors = {"enhancement": "a2eeef", "bug": "d73a4a", "ui": "c2e0c6", "api": "bfd4f2", "documentation": "0075ca",
          "good first issue": "7057ff", "security": "b60205", "tests": "fbca04", "chore": "ededed",
          "accessibility": "5319e7"}
authors = ["alice", "bob", "carol", "dave"]
repo = {"owner": "acme", "name": "widgets", "default_branch": "main", "viewer_login": "mifal-bot",
        "url": "https://github.com/acme/widgets"}
out = {
    "repo": repo,
    "issues": [
        {
            "number": i, "title": title, "body": body, "state": "open",
            "url": f"https://github.com/acme/widgets/issues/{i}",
            "author": authors[i % len(authors)], "labels": labels, "assignees": [],
            "comments_count": 0,
            "created_at": f"2026-11-{9 + i:02d}T09:{i:02d}:00Z", "updated_at": f"2026-11-{9 + i:02d}T09:{i:02d}:00Z",
            "comments": [],
        }
        for i, (title, body, labels) in enumerate(issues, start=1)
    ],
    "labels": colors,
    "prs": [], "reviews": {}, "review_comments": {}, "next_id": 1000, "calls": [],
}
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    json.dump(out, fh, indent=2)
PY
}

if [ "$FAKE" = 1 ]; then
  [ -d "$SANDBOX/.mifal" ] || make_fake_project
  FAKE_STATE="$SANDBOX/.mifal/runtime/fake-github.json"
  [ -f "$FAKE_STATE" ] || { log "seeding fake GitHub issues"; seed_fake_github "$FAKE_STATE"; }
  export MIFAL_FAKE=1 MIFAL_FAKE_GITHUB="$FAKE_STATE" MIFAL_POLL_INTERVAL_S=2
  log "fake mode: no network, no Claude calls (delete $SANDBOX to start over)"
elif [ ! -d "$SANDBOX/.mifal" ]; then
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
