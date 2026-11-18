#!/usr/bin/env bash
# Create (idempotently) the PRIVATE GitHub repo <owner>/mifal-playground with a tiny Node sample app,
# register it in mifal (REAL ~/.mifal, or $MIFAL_HOME) as a repo at ~/dev/mifal-playground, and file 3 seed issues.
#
#   scripts/make-playground.sh [owner]        # default owner: barakbl
#
# Safe to re-run: the repo, the clone, the install and each issue (matched by title) are only
# created when missing. Run it by hand: it writes to your real mifal home. Requires: gh (authenticated), git, node, uv.
set -euo pipefail
. "$(dirname "$0")/_lib.sh"

OWNER="${1:-barakbl}"
NAME="mifal-playground"
SLUG="$OWNER/$NAME"
CLONE="${MIFAL_PLAYGROUND_DIR:-$HOME/dev/$NAME}"

need gh; need git; need node; need npm; need uv
gh auth status >/dev/null 2>&1 || die "gh is not authenticated (run: gh auth login)"

# ---- 1. repository (private) ------------------------------------------------------------
if gh repo view "$SLUG" >/dev/null 2>&1; then
  log "repo $SLUG already exists"
  VISIBILITY="$(gh repo view "$SLUG" --json isPrivate --jq '.isPrivate')"
  [ "$VISIBILITY" = "true" ] || die "$SLUG exists but is PUBLIC; refusing to continue"
else
  log "creating private repo $SLUG"
  gh repo create "$SLUG" --private --description "Sandbox repo for mifal live smoke tests" >/dev/null
fi

# ---- 2. local clone ---------------------------------------------------------------------
if [ -d "$CLONE/.git" ]; then
  log "clone exists at $CLONE"
else
  [ ! -e "$CLONE" ] || die "$CLONE exists and is not a git clone"
  log "cloning $SLUG to $CLONE"
  mkdir -p "$(dirname "$CLONE")"
  gh repo clone "$SLUG" "$CLONE" >/dev/null 2>&1
fi
cd "$CLONE"
git checkout -q main 2>/dev/null || git checkout -q -b main

# ---- 3. sample app (only on an empty repo) ----------------------------------------------
if git rev-parse --verify -q HEAD >/dev/null; then
  log "repo already has commits; not touching the sample app"
else
  log "writing sample app"
  mkdir -p src test
  cat > package.json <<'JSON'
{
  "name": "mifal-playground",
  "version": "0.1.0",
  "private": true,
  "type": "module",
  "description": "A tiny todo-list library used to smoke-test mifal.",
  "scripts": {
    "test": "node --test",
    "lint": "node scripts/lint.mjs"
  }
}
JSON
  cat > src/todos.js <<'JS'
/** A tiny in-memory todo list. */
export class TodoList {
  #items = [];
  #nextId = 1;

  add(title) {
    const clean = String(title ?? '').trim();
    if (!clean) throw new Error('title is required');
    const item = { id: this.#nextId++, title: clean, done: false };
    this.#items.push(item);
    return { ...item };
  }

  complete(id) {
    const item = this.#items.find((i) => i.id === id);
    if (!item) throw new Error(`no todo with id ${id}`);
    item.done = true;
    return { ...item };
  }

  list({ done } = {}) {
    return this.#items
      .filter((i) => done === undefined || i.done === done)
      .map((i) => ({ ...i }));
  }
}
JS
  cat > test/todos.test.js <<'JS'
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { TodoList } from '../src/todos.js';

test('add trims the title and assigns increasing ids', () => {
  const todos = new TodoList();
  assert.deepEqual(todos.add('  write docs '), { id: 1, title: 'write docs', done: false });
  assert.equal(todos.add('ship it').id, 2);
});

test('add rejects an empty title', () => {
  assert.throws(() => new TodoList().add('   '), /title is required/);
});

test('complete marks an item done and list can filter', () => {
  const todos = new TodoList();
  const { id } = todos.add('a');
  todos.add('b');
  todos.complete(id);
  assert.deepEqual(todos.list({ done: true }).map((i) => i.title), ['a']);
  assert.deepEqual(todos.list({ done: false }).map((i) => i.title), ['b']);
});

test('complete throws for an unknown id', () => {
  assert.throws(() => new TodoList().complete(42), /no todo with id 42/);
});
JS
  mkdir -p scripts
  cat > scripts/lint.mjs <<'JS'
// Minimal dependency-free linter: no tabs, no trailing whitespace, no console.log in src/.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

const problems = [];
function walk(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path);
    else if (path.endsWith('.js') || path.endsWith('.mjs')) check(path);
  }
}
function check(path) {
  readFileSync(path, 'utf8').split('\n').forEach((line, i) => {
    const where = `${path}:${i + 1}`;
    if (line.includes('\t')) problems.push(`${where} tab character`);
    if (/\s+$/.test(line)) problems.push(`${where} trailing whitespace`);
    if (path.startsWith('src') && line.includes('console.log')) problems.push(`${where} console.log in src`);
  });
}
['src', 'test', 'scripts'].forEach(walk);
if (problems.length) {
  console.error(problems.join('\n'));
  process.exit(1);
}
console.log('lint clean');
JS
  printf '# mifal-playground\n\nA tiny todo-list library used to smoke-test [mifal](https://github.com/%s/mifal).\n\n## Development\n\n```\nnpm test\nnpm run lint\n```\n' "$OWNER" > README.md
  printf 'node_modules/\n' > .gitignore
  log "verifying tests and lint pass"
  npm test --silent >/dev/null
  npm run lint --silent >/dev/null
  git add -A
  git commit -q -m "Initial sample app"
  git push -q -u origin main
fi

# ---- 4. register the clone in mifal ----------------------------------------------------
# Seeds <clone>/.mifal (agents, checks, default factory) and registers it in $MIFAL_HOME (default ~/.mifal).
MIFAL=(uv run --project "$REPO_ROOT/server" mifal)
if "${MIFAL[@]}" repo list | grep -Fq -- "$CLONE"; then
  log "repo already registered in mifal"
else
  "${MIFAL[@]}" repo add "$CLONE" --id mifal-playground --no-explore
fi
# Commit the shareable .mifal files (config, agents, checks, factories); runtime/ and the DB are git-ignored.
if ! git -C "$CLONE" ls-files --error-unmatch .mifal/config.yaml >/dev/null 2>&1; then
  git -C "$CLONE" add .mifal
  git -C "$CLONE" commit -q -m "Add mifal config" || true
  git -C "$CLONE" push -q origin main || warn "could not push the mifal config commit"
fi

# ---- 5. seed issues (idempotent by title) -----------------------------------------------
ensure_issue() {
  local title="$1" body="$2"
  if gh issue list -R "$SLUG" --state all --limit 200 --json title --jq '.[].title' | grep -Fxq -- "$title"; then
    log "issue exists: $title"
  else
    gh issue create -R "$SLUG" --title "$title" --body "$body" >/dev/null
    ok "created issue: $title"
  fi
}

ensure_issue "Add a remove() method to TodoList" \
"Add \`remove(id)\` to \`TodoList\` in \`src/todos.js\`.

- Removes the item and returns it.
- Throws \`no todo with id <id>\` for an unknown id, like \`complete()\` does.
- Add tests in \`test/todos.test.js\` covering both cases."

ensure_issue "list() should support sorting by title" \
"\`list()\` currently returns items in insertion order. Add an optional \`sort: 'title'\` option that returns items sorted alphabetically (case-insensitive), still combinable with the \`done\` filter.

Add tests, and mention the option in the README."

ensure_issue "Document the TodoList API in the README" \
"The README only shows how to run tests. Add an **API** section describing \`add\`, \`complete\` and \`list\` with a short usage example for each. Keep it under 40 lines."

ok "playground ready: https://github.com/$SLUG (clone: $CLONE)"
printf '\n  Next:\n    %sscripts/smoke-live.sh %s%s\n\n' "$C_BOLD" "$CLONE" "$C_RESET"
