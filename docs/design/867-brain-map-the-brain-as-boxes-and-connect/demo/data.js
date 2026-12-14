/* Fake brain data for the Brain Map demo. Shaped like BrainNote / BrainPendingNote / BrainNoteUse
 * (server/src/mifal/schemas/brain.py). Nothing here is real: repos, runs, tickets and commits are invented.
 * "Today" in the demo is 2026-12-14. */
(function () {
  'use strict';

  // deterministic random so every load looks the same
  function rng(seed) {
    return function () {
      seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const R = rng(867);
  const int = (a, b) => a + Math.floor(R() * (b - a + 1));
  const pick = (a) => a[Math.floor(R() * a.length)];
  const hex = () => Math.floor(R() * 0xfffffff).toString(16).padStart(7, '0');
  const pad2 = (n) => String(n).padStart(2, '0');
  const DAY = 864e5;
  const T0 = Date.UTC(2026, 11, 14);
  const day = (ago) => new Date(T0 - ago * DAY).toISOString().slice(0, 10);
  const iso = (ago) => new Date(T0 - ago * DAY + int(7, 20) * 36e5 + int(0, 59) * 6e4).toISOString().slice(0, 19) + 'Z';

  const DIR = { howto: 'how-to-run', gotcha: 'gotchas', convention: 'conventions', decision: 'decisions' };
  const ROLES = ['planner', 'coder', 'coder', 'coder', 'reviewer', 'tester', 'fixer'];
  const STEP_OF = { planner: '01', coder: '04', reviewer: '05', tester: '06', fixer: '07', librarian: '09' };

  const notes = [];
  const together = [];

  function idFor(repo, type, slug) {
    if (type === 'topic') return 'topics/' + slug;
    if (type === 'hub') return 'repos/' + repo + '/_hub';
    return 'repos/' + repo + '/' + DIR[type] + '/' + slug;
  }
  function resolveRef(repo, ref) {
    if (ref.startsWith('topics/') || ref.startsWith('repos/')) return ref;
    if (ref === '_hub') return 'repos/' + repo + '/_hub';
    return 'repos/' + repo + '/' + ref;
  }

  function genUses(opened, cited, inlined, shown, lastAgo) {
    const total = Math.min(opened + cited + inlined, 9);
    const out = [];
    for (let i = 0; i < total; i++) {
      const role = pick(ROLES);
      const ticket = int(690, 866);
      const how = i < cited ? 'cited' : i < cited + inlined ? 'inlined' : 'opened';
      out.push({ ticket: '#' + ticket, run: ticket + '/' + int(1, 3), step: STEP_OF[role], role, how, at: iso(lastAgo + i * int(1, 6)) });
    }
    if (shown > 0 && out.length < 10) {
      const t = int(690, 866);
      out.push({ ticket: '#' + t, run: t + '/1', step: '01', role: 'planner', how: 'shown', at: iso(lastAgo + 1) });
    }
    return out.sort((a, b) => (a.at < b.at ? 1 : -1));
  }

  function genHistory(addedAgo, updatedAgo, title) {
    const h = [];
    const added = Math.max(addedAgo, updatedAgo);
    h.push({ commit: hex(), date: day(added), msg: 'librarian: add "' + title + '" from run ' + int(600, 800) + '/1',
      diff: '@@ -0,0 +1,9 @@\n+---\n+type: note\n+verified: ' + day(added) + '\n+---\n+# ' + title + '\n+' });
    if (updatedAgo < added) {
      h.unshift({ commit: hex(), date: day(updatedAgo), msg: 'librarian: merge evidence from run ' + int(800, 866) + '/' + int(1, 2),
        diff: '@@ -12,3 +12,5 @@\n ## Evidence\n-- one run reported it\n+- reported by ' + int(2, 5) + ' runs\n+- `step 04` → exit 0 after the fix' });
    }
    return h;
  }

  function add(repo, slug, type, title, o) {
    o = o || {};
    const id = idFor(repo, type, slug);
    const never = !!o.never;
    const opened = o.opened != null ? o.opened : never ? 0 : int(1, 22);
    const cited = o.cited != null ? o.cited : never ? 0 : int(0, Math.max(1, Math.floor(opened / 2)));
    const inlined = o.inlined != null ? o.inlined : never ? 0 : int(0, 4);
    const shown = o.shown != null ? o.shown : opened + cited + int(2, 30);
    const verifiedAgo = o.verifiedAgo != null ? o.verifiedAgo : int(4, 80);
    const updatedAgo = o.updatedAgo != null ? o.updatedAgo : int(9, 70);
    const addedAgo = o.addedAgo != null ? o.addedAgo : Math.max(updatedAgo, int(30, 160));
    const lastAgo = o.lastAgo != null ? o.lastAgo : int(0, 20);
    const verified = o.verified !== undefined ? o.verified : day(verifiedAgo);
    const n = {
      id, path: id + '.md', title, type,
      kind: o.kind != null ? o.kind : '',
      repos: o.repos || [repo],
      sources: o.sources || [int(600, 866) + '-' + int(1, 2) + '/' + pick(['04-coder', '05-reviewer', '06-tester', '01-planner'])],
      verified,
      updated: day(updatedAgo),
      last_confirmed: o.last_confirmed !== undefined ? o.last_confirmed : verified,
      confirmed_commit: o.confirmed_commit !== undefined ? o.confirmed_commit : verified ? hex() : null,
      recheck_pending: !!o.recheck,
      team: o.team != null ? o.team : true,
      summary: o.summary || '',
      backlinks: 0,
      orphan: false,
      stale: false,
      obsidian_url: 'obsidian://open?vault=brain&file=' + encodeURIComponent(id),
      shown, inlined, opened, cited,
      last_used: never ? null : iso(lastAgo),
      // from the pending diff / librarian (BrainPendingNote)
      why: o.why != null ? o.why : '',
      solves: o.solves != null ? o.solves : '',
      trigger: o.trigger != null ? o.trigger : '',
      evidence: o.evidence || [],
      runs: o.runs != null ? o.runs : int(1, 4),
      // demo-only relations and history
      paths: o.paths || [],
      linkRefs: o.links || [],
      broken: o.broken || [],
      ambiguous: o.ambiguous || [],
      pending: o.pending || null, // null | 'added' | 'modified'
      uses: o.uses || (never ? [] : genUses(opened, cited, inlined, shown, lastAgo)),
      history: o.history || genHistory(addedAgo, updatedAgo, title),
      log: o.log || [day(addedAgo) + ' · add · ' + id + ' · from run ' + int(600, 800) + '/1'],
      rechecks: o.rechecks || [],
      body_md: o.body_md || '',
      _repo: repo,
    };
    notes.push(n);
    return n;
  }

  /* ------------------------------------------------------------------ acme/app (the main demo repo) */
  const A = 'acme/app';
  add(A, '_hub', 'hub', 'acme/app: start here', {
    opened: 48, cited: 6, inlined: 31, shown: 120, verifiedAgo: 6, updatedAgo: 3, kind: '',
    summary: 'Monorepo: FastAPI server in server/, Svelte web app in web/. Start with How to run, then the Gotchas.',
    links: ['how-to-run/run-tests', 'how-to-run/start-dev-server', 'how-to-run/build-web', 'gotchas/uv-sync-stale-lock', 'conventions/api-error-shape', 'decisions/sqlite-over-postgres', 'decisions/sse-not-websockets'],
    body_md: '# acme/app: start here\n\nMonorepo with a **FastAPI** server (`server/`) and a **Svelte** web app (`web/`).\n\n## First steps\n- [[run-tests]] before and after every change\n- [[start-dev-server]] for manual checks\n- Read [[uv-sync-stale-lock]] if `uv sync` fails\n\n## Rules of the house\n- Errors follow [[api-error-shape]]\n- Storage is SQLite: see [[sqlite-over-postgres]]',
  });

  // how-to-run
  add(A, 'run-tests', 'howto', 'Run the test suite', {
    kind: 'test-howto', opened: 41, cited: 22, inlined: 12, verifiedAgo: 9, updatedAgo: 9,
    summary: 'From server/: `uv run pytest -q`. The web tests run with `pnpm test` from web/. Both must pass before a PR.',
    why: 'Agents kept running pytest from the repo root, which misses the server conftest.', solves: 'A green test run on the first try.',
    trigger: 'failure', evidence: ['`pytest -q` (repo root) → exit 4 "no tests ran"', '`cd server && uv run pytest -q` → exit 0, 1 204 passed', 'server/pyproject.toml:41'],
    paths: ['server/pyproject.toml', 'server/tests/conftest.py'], links: ['_hub', 'topics/uv', 'gotchas/sqlite-locked-in-tests'],
    sources: ['812-1/04-coder', '833-2/06-tester'],
  });
  add(A, 'start-dev-server', 'howto', 'Start the dev server', {
    kind: '', verified: null, opened: 14, cited: 3, why: '', solves: '', trigger: '',
    summary: '`make dev` starts the API on :8000 and Vite on :5173 with the /api proxy.',
    paths: ['Makefile', 'web/vite.config.ts'], links: ['_hub', 'gotchas/playwright-port-in-use'], sources: ['790-1/04-coder'],
  });
  add(A, 'build-web', 'howto', 'Build the web app', {
    kind: 'environment', opened: 9, cited: 4, summary: '`pnpm -C web build`; the output lands in server/static and is served by FastAPI.',
    paths: ['web/package.json', 'server/src/app/static.py'], links: ['_hub', 'gotchas/pnpm-store-mismatch'], sources: ['801-1/04-coder'],
    trigger: 'observation', why: 'The build output path is not obvious from the Vite config alone.', solves: 'Agents stop looking for web/dist.',
  });
  add(A, 'seed-local-db', 'howto', 'Seed a local database', {
    kind: 'environment', opened: 6, cited: 1, summary: '`uv run python -m app.seed --demo` fills a fresh SQLite file with 40 demo projects.',
    paths: ['server/src/app/seed.py'], links: ['decisions/sqlite-over-postgres', 'topics/sqlite-wal'], sources: ['801-1/04-coder'],
  });
  add(A, 'run-e2e', 'howto', 'Run the Playwright end-to-end tests', {
    kind: 'test-howto', never: true, shown: 7, summary: '`pnpm -C web e2e` needs the dev server running; use `--headed` to watch.',
    paths: ['web/playwright.config.ts'], links: ['topics/playwright', 'gotchas/playwright-port-in-use'], sources: ['851-1/06-tester'],
  });

  // gotchas
  add(A, 'uv-sync-stale-lock', 'gotcha', 'uv sync fails after a lockfile merge', {
    kind: 'environment', opened: 21, cited: 9, inlined: 5, shown: 64, verifiedAgo: 115, updatedAgo: 42, addedAgo: 168, lastAgo: 1,
    last_confirmed: '2026-08-21', confirmed_commit: 'b41e9d2',
    summary: 'After merging main, `uv sync --frozen` can fail with "lockfile needs to be updated" when two branches bumped different deps. Run `uv lock` (no upgrade), commit the lock, never hand-edit uv.lock.',
    why: 'Three Coder steps lost 6 to 9 minutes each retrying uv sync after a rebase before one of them found the fix.',
    solves: 'Stops agents from looping on a failing install after a rebase onto main.',
    trigger: 'failure', runs: 3,
    evidence: ['`uv sync --frozen` → exit 1 "lockfile needs to be updated"', '`uv lock` → exit 0, 2 packages updated', 'server/uv.lock:1', 'tr:842-1-04#cmd-17'],
    paths: ['server/uv.lock', 'server/pyproject.toml', 'scripts/bootstrap.sh'],
    links: ['_hub', 'topics/uv', 'how-to-run/run-tests', 'decisions/uv-over-poetry'],
    sources: ['842-1/04-coder', '833-2/04-coder', '812-1/07-fixer'],
    uses: [
      { ticket: '#866', run: '866/1', step: '04', role: 'coder', how: 'cited', at: '2026-12-13T16:42:00Z' },
      { ticket: '#864', run: '864/1', step: '01', role: 'planner', how: 'shown', at: '2026-12-12T09:10:00Z' },
      { ticket: '#859', run: '859/2', step: '04', role: 'coder', how: 'opened', at: '2026-12-10T14:05:00Z' },
      { ticket: '#856', run: '856/1', step: '07', role: 'fixer', how: 'cited', at: '2026-12-08T11:31:00Z' },
      { ticket: '#851', run: '851/1', step: '04', role: 'coder', how: 'inlined', at: '2026-12-03T17:20:00Z' },
      { ticket: '#848', run: '848/1', step: '05', role: 'reviewer', how: 'opened', at: '2026-11-29T10:02:00Z' },
      { ticket: '#842', run: '842/1', step: '04', role: 'coder', how: 'cited', at: '2026-11-24T15:47:00Z' },
      { ticket: '#833', run: '833/2', step: '04', role: 'coder', how: 'opened', at: '2026-11-12T08:55:00Z' },
    ],
    history: [
      { commit: 'e7c20a1', date: '2026-11-02', msg: 'librarian: merge evidence from run 842/1 (3rd report)',
        diff: '@@ -9,4 +9,6 @@\n ## Fix\n-Run `uv lock --upgrade`.\n+Run `uv lock` **without** `--upgrade`, then commit uv.lock.\n+Never hand-edit uv.lock: the hashes break.\n ## Evidence\n+- `uv lock` → exit 0, 2 packages updated (run 842/1)' },
      { commit: '9a4f3d0', date: '2026-08-21', msg: 're-check: confirmed against b41e9d2',
        diff: '@@ -3,2 +3,2 @@\n-verified: 2026-06-30\n+verified: 2026-08-21' },
      { commit: '3be81c7', date: '2026-06-29', msg: 'librarian: add "uv sync fails after a lockfile merge" from run 812/1',
        diff: '@@ -0,0 +1,14 @@\n+---\n+type: gotcha\n+kind: environment\n+---\n+# uv sync fails after a lockfile merge\n+Run `uv lock --upgrade` and retry.' },
    ],
    log: [
      '2026-11-02 · update · gotchas/uv-sync-stale-lock · merged evidence from 842/1',
      '2026-08-21 · re-check · confirmed (b41e9d2)',
      '2026-06-30 · re-check · rewrite: --upgrade pulled unrelated bumps',
      '2026-06-29 · add · gotchas/uv-sync-stale-lock · from run 812/1',
    ],
    rechecks: [
      { date: '2026-08-21', result: 'confirmed', commit: 'b41e9d2', note: 'Fix still works; uv 0.9.4.' },
      { date: '2026-06-30', result: 'rewrite', commit: '41d07ee', note: '`--upgrade` pulled unrelated bumps; advise plain `uv lock`.' },
    ],
    body_md: '---\ntype: gotcha\nkind: environment\nverified: 2026-08-21\nsources: [842-1/04-coder, 833-2/04-coder, 812-1/07-fixer]\n---\n# uv sync fails after a lockfile merge\n\nAfter merging `main`, `uv sync --frozen` can fail with:\n\n```\nerror: The lockfile at `uv.lock` needs to be updated, but `--frozen` was provided.\n```\n\nIt happens when two branches bumped **different** dependencies and git merged `uv.lock` cleanly on text but not on meaning.\n\n## Fix\n- Run `uv lock` **without** `--upgrade` from `server/`\n- Commit `uv.lock` with the merge\n- Never hand-edit `uv.lock`: the hashes break\n\n## Evidence\n- `uv sync --frozen` → exit 1 (runs 812/1, 833/2, 842/1)\n- `uv lock` → exit 0, 2 packages updated\n\n## See also\n- [[run-tests]]\n- [[uv-over-poetry]]\n- [[uv]]',
  });
  add(A, 'sqlite-locked-in-tests', 'gotcha', 'SQLite "database is locked" in parallel tests', {
    kind: 'flaky-test', opened: 17, cited: 8,
    summary: 'pytest-xdist workers share one SQLite file. Give each worker its own tmp DB through the `db_path` fixture; WAL alone does not fix it.',
    why: 'A reviewer saw the same flaky failure in 4 PRs.', solves: 'Removes the most common false-red CI run.',
    trigger: 'failure', evidence: ['server/tests/conftest.py:58', '`pytest -n 4` → sqlite3.OperationalError: database is locked'],
    paths: ['server/tests/conftest.py', 'server/src/app/db.py'],
    links: ['topics/sqlite-wal', 'how-to-run/run-tests'], broken: ['[[xdist-fixtures]]'],
    sources: ['833-2/06-tester', '812-1/07-fixer'],
  });
  add(A, 'playwright-port-in-use', 'gotcha', 'Playwright fails when port 5173 is already taken', {
    kind: 'environment', opened: 3, cited: 1, updatedAgo: 2, addedAgo: 2, verifiedAgo: 2,
    summary: 'A leftover Vite from an earlier step keeps :5173. Playwright then tests the stale app. Set `reuseExistingServer: false` and kill the port first.',
    why: 'Run 864/1 tested yesterday\'s build for 20 minutes.', solves: 'E2E runs test the code of this branch.',
    trigger: 'repair', evidence: ['web/playwright.config.ts:12', '`lsof -i :5173` → node (pid 4121)'],
    paths: ['web/playwright.config.ts', 'web/vite.config.ts'], links: ['topics/playwright', 'how-to-run/run-e2e'],
    sources: ['864-1/06-tester'],
  });
  add(A, 'tz-naive-datetimes', 'gotcha', 'Naive datetimes break the run timeline', {
    kind: 'architecture', opened: 11, cited: 5, recheck: true,
    summary: 'Store and compare datetimes in UTC with tzinfo. `datetime.utcnow()` returns a naive value and sorts wrongly against aware ones.',
    why: 'The timeline showed steps finishing before they started.', solves: 'Correct durations and ordering.',
    trigger: 'failure', evidence: ['server/src/app/timeline.py:88', 'TypeError: can\'t compare offset-naive and offset-aware datetimes'],
    paths: ['server/src/app/timeline.py', 'server/src/app/db.py'], links: ['conventions/api-error-shape'],
    sources: ['842-1/04-coder'],
  });
  add(A, 'pnpm-store-mismatch', 'gotcha', 'pnpm store path differs between CI and local', {
    kind: 'environment', never: true, shown: 12,
    summary: 'CI caches ~/.pnpm-store, local uses ~/Library/pnpm. A cold CI cache adds 3 minutes; it is not a failure.',
    trigger: 'observation', paths: ['.github/workflows/ci.yml'], links: ['how-to-run/build-web'], sources: ['801-1/04-coder'],
  });
  add(A, 'flaky-websocket-test', 'gotcha', 'test_ws_reconnect is flaky under load', {
    kind: 'flaky-test', opened: 2, cited: 0, pending: 'added', updatedAgo: 1, addedAgo: 1, verifiedAgo: 1,
    summary: 'The reconnect test waits on a fixed sleep. Under load the server is slower and the assert fires early. Wait for the event instead.',
    why: 'Failed twice in a row in run 866/1 and passed on retry.', solves: 'One fewer retry per CI run.',
    trigger: 'failure', evidence: ['server/tests/test_ws.py:132', '`pytest tests/test_ws.py -p chaos` → 3 of 10 failed'],
    paths: ['server/tests/test_ws.py'], links: ['conventions/no-sleep-in-tests', 'decisions/sse-not-websockets'],
    sources: ['866-1/06-tester'],
  });
  add(A, 'vite-proxy-cookie', 'gotcha', 'Vite dev proxy drops the session cookie when the API runs on a different port and SameSite is Lax, so every request after login comes back 401 in Chromium but not in Firefox', {
    kind: 'environment', opened: 5, cited: 2,
    summary: 'In dev, the API sets the session cookie for localhost:8000 while the page runs on :5173. Chromium refuses to send it through the proxy unless `cookieDomainRewrite` is set; the helper that does it lives in web/src/lib/api/clientSessionCookieRewriteMiddlewareForLocalDevelopmentOnlyDoNotShipToProductionBuildsOrTheCookieLeaks.ts and must stay out of the production bundle, which the build checks with an import guard.',
    why: 'Login worked for the reviewer in Firefox and failed for the tester in Chromium.', solves: 'Same dev login behaviour in every browser.',
    trigger: 'answer', paths: ['web/vite.config.ts', 'web/src/lib/api/client.ts'], links: ['how-to-run/start-dev-server'],
    sources: ['848-1/05-reviewer'],
  });

  // conventions
  add(A, 'commit-messages', 'convention', 'Commit messages: imperative, with the ticket', {
    kind: 'convention', opened: 19, cited: 11, summary: '`Fix timeline sort (#842)`. Imperative mood, ticket number at the end, no trailing period.',
    paths: [], links: ['_hub'], sources: ['790-1/05-reviewer'], trigger: 'observation',
  });
  add(A, 'api-error-shape', 'convention', 'API errors return {error, detail, request_id}', {
    kind: 'convention', opened: 23, cited: 14, summary: 'Every 4xx/5xx body is `{"error": code, "detail": text, "request_id": id}`; raise `ApiError`, never `HTTPException` directly.',
    why: 'Reviewers sent back 5 PRs for ad-hoc error bodies.', solves: 'One error shape for the web client to parse.',
    trigger: 'observation', evidence: ['server/src/app/errors.py:14'], paths: ['server/src/app/errors.py', 'web/src/lib/api/client.ts'],
    links: ['_hub', 'gotchas/tz-naive-datetimes'], sources: ['801-1/05-reviewer', '812-1/05-reviewer'],
  });
  add(A, 'test-naming', 'convention', 'Test names say the behaviour', {
    kind: 'convention', opened: 7, cited: 2, summary: '`test_retry_stops_after_three_failures`, not `test_retry_2`.', paths: ['server/tests/'], links: ['how-to-run/run-tests'], sources: ['790-1/05-reviewer'],
  });
  add(A, 'no-sleep-in-tests', 'convention', 'No sleep() to wait in tests', {
    kind: 'convention', opened: 15, cited: 9, summary: 'Wait for the event or poll with a deadline. A fixed sleep is either slow or flaky.',
    trigger: 'failure', paths: ['server/tests/test_ws.py', 'server/tests/conftest.py'], links: ['gotchas/flaky-websocket-test', 'gotchas/sqlite-locked-in-tests'],
    sources: ['833-2/06-tester', '866-1/06-tester'],
  });
  add(A, 'css-tokens-only', 'convention', 'Use design tokens, never raw colours', {
    kind: '', verified: null, opened: 4, cited: 1, why: '', solves: '', trigger: '',
    summary: 'Components use `var(--…)` from tokens.css.', paths: ['web/src/app.css'], links: [], sources: ['848-1/05-reviewer'],
  });

  // decisions
  add(A, 'sqlite-over-postgres', 'decision', 'SQLite, not Postgres, for the app database', {
    kind: 'decision', opened: 12, cited: 6, summary: 'One-machine deploy; SQLite in WAL mode is enough for our write rate. Revisit above 50 writes/s.',
    why: 'Planners kept proposing a Postgres migration.', solves: 'Stops re-litigating the storage choice.',
    trigger: 'answer', paths: ['server/src/app/db.py'], links: ['topics/sqlite-wal', '_hub'], sources: ['790-1/01-planner'],
  });
  add(A, 'sse-not-websockets', 'decision', 'Server-sent events for live updates', {
    kind: 'decision', opened: 10, cited: 4, pending: 'modified', summary: 'Live run updates use SSE. WebSockets only for the terminal view.',
    why: 'SSE survives the corporate proxy; WebSockets did not.', solves: 'Live updates behind proxies.',
    trigger: 'answer', paths: ['server/src/app/events.py', 'web/src/lib/live.ts'], links: ['topics/server-sent-events', '_hub'],
    sources: ['812-1/01-planner', '859-2/04-coder'],
  });
  add(A, 'monorepo-layout', 'decision', 'One repo for server and web', {
    kind: 'architecture', opened: 8, cited: 2, summary: 'server/ and web/ ship together; the API types are generated into web/src/lib/api/types.',
    paths: ['web/src/lib/api/types/'], links: ['_hub'], sources: ['790-1/01-planner'],
  });
  add(A, 'uv-over-poetry', 'decision', 'uv, not Poetry, for Python deps', {
    kind: 'decision', opened: 6, cited: 3, verifiedAgo: 140, summary: 'uv is 10x faster in CI and handles the workspace. Poetry files were removed in #612.',
    paths: ['server/pyproject.toml', 'server/uv.lock'], links: ['topics/uv', 'gotchas/uv-sync-stale-lock'], sources: ['612-1/01-planner'],
  });

  // topics (shared across repos)
  add(A, 'sqlite-wal', 'topic', 'SQLite WAL mode', {
    repos: ['acme/app', 'acme/billing', 'acme/monolith'], opened: 13, cited: 4, kind: 'architecture',
    summary: 'WAL lets readers run during a write; one writer at a time still. Checkpoint on shutdown.', paths: ['server/src/app/db.py'], links: [], sources: ['790-1/04-coder'],
  });
  add(A, 'server-sent-events', 'topic', 'Server-sent events', {
    repos: ['acme/app'], opened: 5, cited: 1, summary: 'One-way stream over HTTP; reconnects on its own with Last-Event-ID.', links: ['decisions/sse-not-websockets'], sources: ['812-1/01-planner'],
  });
  add(A, 'playwright', 'topic', 'Playwright', {
    repos: ['acme/app', 'acme/docs-site'], opened: 4, cited: 1, summary: 'Browser tests for the web app and the docs search.', links: ['how-to-run/run-e2e'], sources: ['851-1/06-tester'],
  });
  add(A, 'uv', 'topic', 'uv (Python packaging)', {
    repos: ['acme/app', 'acme/billing'], opened: 9, cited: 2, summary: 'uv manages the venv and the lock. `uv run` puts the project venv first on PATH.', links: ['decisions/uv-over-poetry'], sources: ['612-1/01-planner'],
  });

  /* ------------------------------------------------------------------ acme/billing (all healthy) */
  const B = 'acme/billing';
  const healthy = { verifiedAgo: 0 };
  function hb(slug, type, title, summary, extra) {
    return add(B, slug, type, title, Object.assign({ verifiedAgo: int(3, 60), updatedAgo: int(10, 60), opened: int(3, 20), summary }, extra || {}));
  }
  void healthy;
  hb('_hub', 'hub', 'acme/billing: start here', 'Go service that turns usage into invoices. Stripe is the source of truth for payments.', { links: ['how-to-run/run-tests', 'gotchas/stripe-test-clock', 'decisions/stripe-is-truth'], opened: 30 });
  hb('run-tests', 'howto', 'Run the billing tests', '`go test ./...` with `STRIPE_KEY` unset uses the fake client.', { links: ['_hub'], kind: 'test-howto', paths: ['internal/stripe/fake.go'] });
  hb('local-webhooks', 'howto', 'Receive Stripe webhooks locally', '`stripe listen --forward-to localhost:8080/hooks` and export the signing secret it prints.', { links: ['topics/stripe-webhooks'] });
  hb('migrate', 'howto', 'Run the migrations', '`make migrate` applies goose migrations to the local SQLite file.', { links: ['topics/sqlite-wal'] });
  hb('stripe-test-clock', 'gotcha', 'Test clocks expire after 30 days', 'Create a fresh test clock per test run; reused clocks fail with resource_missing.', { kind: 'flaky-test', links: ['_hub'] });
  hb('rounding', 'gotcha', 'Round money only at the invoice line', 'Rounding per usage record drifts by cents over a month. Keep micro-units until the line total.', { links: ['decisions/integer-money'] });
  hb('idempotency', 'gotcha', 'Webhook handlers must be idempotent', 'Stripe retries for 3 days; key the handler on event.id.', { links: ['topics/stripe-webhooks'] });
  hb('errors-wrap', 'convention', 'Wrap errors with %w and context', '`fmt.Errorf("charge %s: %w", id, err)`; no bare returns.', {});
  hb('table-tests', 'convention', 'Table-driven tests', 'One test function per behaviour with a cases table.', { links: ['how-to-run/run-tests'] });
  hb('money-type', 'convention', 'Money is a Micros int64', 'Never float64 for amounts.', { links: ['decisions/integer-money'] });
  hb('stripe-is-truth', 'decision', 'Stripe is the source of truth for payments', 'We mirror payment state from webhooks and never write it first.', { kind: 'decision' });
  hb('integer-money', 'decision', 'Integer micro-units for money', 'Amounts are int64 micro-units; display formatting happens at the edge.', { kind: 'decision' });
  hb('stripe-webhooks', 'topic', 'Stripe webhooks', 'Signed POSTs; verify with the endpoint secret before parsing.', { repos: [B] });
  together.push(['repos/acme/billing/gotchas/idempotency', 'topics/stripe-webhooks', 6], ['repos/acme/billing/conventions/money-type', 'repos/acme/billing/decisions/integer-money', 9]);

  /* ------------------------------------------------------------------ acme/docs-site (few notes) */
  const S = 'acme/docs-site';
  add(S, '_hub', 'hub', 'acme/docs-site: start here', { summary: 'Astro docs site with Pagefind search.', links: ['how-to-run/run-docs', 'gotchas/search-index'], opened: 6 });
  add(S, 'run-docs', 'howto', 'Run the docs locally', { summary: '`pnpm dev` on :4321.', links: ['_hub'], kind: 'test-howto' });
  add(S, 'search-index', 'gotcha', 'Search index is only built in production builds', { summary: 'Pagefind runs after `astro build`; dev shows no results.', verifiedAgo: 133, links: ['topics/playwright'], kind: 'environment' });
  add(S, 'mdx-frontmatter', 'convention', 'Every page needs title and description', { summary: 'The build fails without both front-matter fields.', links: ['_hub'] });
  add(S, 'static-hosting', 'decision', 'Static hosting on the CDN', { summary: 'No server; previews per PR.', kind: 'decision', links: [] });

  /* ------------------------------------------------------------------ acme/new-service (empty brain) */
  add('acme/new-service', '_hub', 'hub', 'acme/new-service: start here', {
    summary: 'No notes yet. The librarian adds notes after runs on this repo finish.', opened: 0, cited: 0, inlined: 0, shown: 0, never: true, links: [],
  });

  /* ------------------------------------------------------------------ acme/monolith (300 notes, generated) */
  const M = 'acme/monolith';
  const mon = [add(M, '_hub', 'hub', 'acme/monolith: start here', { summary: 'Java + Go monolith with 40 services. Use the service map before touching anything.', opened: 70, links: [] })];
  const TOOLS = ['Gradle', 'Jest', 'Docker Compose', 'Postgres', 'Redis', 'the Kafka consumer', 'Terraform', 'golangci-lint', 'Webpack', 'Flyway', 'the auth service', 'pytest', 'OpenAPI codegen', 'the Helm chart', 'Nginx'];
  const PROBLEMS = ['times out on a cold cache', 'needs the VPN profile', 'breaks after a rebase', 'leaks a temp dir', 'fails on Apple silicon', 'reads the wrong .env', 'hangs without a TTY', 'drops UTF-8 in logs'];
  const CONV = ['Package names', 'Log fields', 'Metric names', 'Feature flags', 'Error codes', 'Migration files', 'Config keys', 'Test fixtures', 'Branch names', 'HTTP clients'];
  const CONV2 = ['in billing', 'in search', 'in auth', 'in the gateway', 'in reports', 'in ingest', 'in admin'];
  const DEC = ['Use', 'Keep', 'Drop', 'Prefer'];
  const DEC2 = ['gRPC between services', 'one Postgres per domain', 'feature flags in LaunchConfig', 'Bazel for Go only', 'JSON logs everywhere', 'blue-green deploys', 'the shared HTTP client', 'nightly full test runs', 'Testcontainers', 'protobuf v3', 'a single CI pipeline', 'service owners in CODEOWNERS'];
  const TOP = ['Kafka', 'Postgres', 'Redis', 'gRPC', 'OpenTelemetry', 'Gradle', 'Helm', 'Terraform', 'Flyway', 'Nginx', 'JWT', 'S3', 'Elasticsearch', 'Bazel', 'Protobuf', 'Docker', 'Jest', 'Webpack', 'Go modules', 'Spring Boot'];
  const SVC = ['billing', 'search', 'auth', 'gateway', 'reports', 'ingest', 'admin'];
  const runPool = Array.from({ length: 60 }, () => int(400, 866) + '-' + int(1, 3) + '/' + pick(['04-coder', '05-reviewer', '06-tester']));
  const pathPool = Array.from({ length: 80 }, (_, i) => pick(['services/', 'libs/', 'deploy/']) + SVC[i % 7] + '/' + pick(['main.go', 'build.gradle', 'config.yaml', 'Dockerfile', 'handler.go', 'schema.sql', 'client.ts']));
  function monAdd(slug, type, title, kind) {
    const r = R();
    const o = {
      kind, summary: title + '. Seen in ' + int(1, 6) + ' runs on ' + pick(SVC) + '.',
      sources: [pick(runPool)].concat(R() < 0.3 ? [pick(runPool)] : []),
      paths: [pick(pathPool)].concat(R() < 0.4 ? [pick(pathPool)] : []),
      never: r < 0.15, verifiedAgo: R() < 0.06 ? int(95, 200) : int(3, 85),
      pending: R() < 0.03 ? pick(['added', 'modified']) : null,
      broken: R() < 0.02 ? ['[[' + pick(TOP).toLowerCase().replace(/\s+/g, '-') + '-old]]'] : [],
      updatedAgo: R() < 0.04 ? int(0, 6) : int(9, 120), uses: [], history: undefined,
    };
    if (!o.never) { o.opened = Math.floor(Math.pow(R(), 3) * 40); o.cited = Math.floor(o.opened * R() * 0.6); }
    o.uses = o.never ? [] : undefined;
    const n = add(M, slug, type, title, o);
    mon.push(n);
    return n;
  }
  for (let i = 0; i < 30; i++) monAdd('run-' + i, 'howto', 'Run ' + SVC[i % 7] + ' ' + ['tests', 'locally', 'migrations', 'the linter', 'the e2e suite'][Math.floor(i / 7) % 5], 'test-howto');
  for (let i = 0; i < 95; i++) monAdd('g-' + i, 'gotcha', TOOLS[i % 15].replace(/^the /, (m) => (i % 15 === 0 ? m : 'The ')) + ' ' + PROBLEMS[Math.floor(i / 15) % 8] + (i >= 120 ? ' (2)' : ''), pick(['environment', 'flaky-test', 'environment', '']));
  for (let i = 0; i < 70; i++) monAdd('c-' + i, 'convention', CONV[i % 10] + ' ' + CONV2[Math.floor(i / 10) % 7], 'convention');
  for (let i = 0; i < 45; i++) monAdd('d-' + i, 'decision', DEC[Math.floor(i / 12) % 4] + ' ' + DEC2[i % 12], 'decision');
  for (let i = 0; i < 59; i++) monAdd('t-' + (TOP[i % 20].toLowerCase().replace(/\s+/g, '-')) + '-' + i, 'topic', TOP[i % 20] + (i >= 20 ? ' in ' + SVC[i % 7] : ''), '');
  // fix capitalisation of generated gotcha titles
  mon.forEach((n) => { n.title = n.title.charAt(0).toUpperCase() + n.title.slice(1); });
  // links inside the monolith
  mon.forEach((n, i) => {
    if (n.type === 'hub') return;
    const k = int(0, 2);
    for (let j = 0; j < k; j++) n.linkRefs.push(mon[int(1, mon.length - 1)].id);
    if (R() < 0.08) n.linkRefs.push(mon[0].id);
    if (i % 12 === 0) mon[0].linkRefs.push(n.id);
  });
  for (let i = 0; i < 110; i++) together.push([mon[int(1, mon.length - 1)].id, mon[int(1, mon.length - 1)].id, int(2, 14)]);

  /* ------------------------------------------------------------------ used together (acme/app) */
  const a = (r) => 'repos/acme/app/' + r;
  together.push(
    [a('gotchas/uv-sync-stale-lock'), a('how-to-run/run-tests'), 14],
    [a('gotchas/uv-sync-stale-lock'), 'topics/uv', 7],
    [a('gotchas/sqlite-locked-in-tests'), a('conventions/no-sleep-in-tests'), 9],
    [a('how-to-run/run-tests'), a('conventions/test-naming'), 5],
    [a('conventions/api-error-shape'), a('conventions/commit-messages'), 4],
    [a('decisions/sse-not-websockets'), a('gotchas/flaky-websocket-test'), 3],
    [a('how-to-run/start-dev-server'), a('gotchas/vite-proxy-cookie'), 4],
    [a('decisions/sqlite-over-postgres'), 'topics/sqlite-wal', 6],
  );

  /* ------------------------------------------------------------------ resolve links, backlinks, staleness */
  const byId = new Map(notes.map((n) => [n.id, n]));
  notes.forEach((n) => {
    n.links = n.linkRefs.map((r) => resolveRef(n._repo, r)).filter((id) => id !== n.id && byId.has(id));
  });
  notes.forEach((n) => n.links.forEach((t) => { byId.get(t).backlinks++; }));
  notes.forEach((n) => {
    n.orphan = n.backlinks === 0 && n.type !== 'hub';
    n.stale = !!n.verified && (T0 - Date.parse(n.verified)) / DAY > 90;
  });

  /* ------------------------------------------------------------------ Ask chats kept per note */
  const chats = {
    'repos/acme/app/gotchas/uv-sync-stale-lock': {
      question: 'Is this still true on main?',
      answer: 'Mostly. `server/uv.lock` was regenerated in #851 (3 Dec) and `uv sync --frozen` still fails the same way after a conflicting merge (I checked the step log of run 856/1, command 9).\n\nTwo things changed since the note was verified on 21 Aug:\n- CI now runs `uv lock --check` (`.github/workflows/ci.yml:31`), so the failure shows up before the tests.\n- `scripts/bootstrap.sh` no longer passes `--frozen`; only CI does.',
      cost_usd: 0.04,
      followup: 'Can you fix the note?',
      proposal: {
        answer: 'The fix section is right, but the note should say where the failure shows up now. Here is a proposed change; it goes to the pending diff and waits for approval.',
        cost_usd: 0.03,
        title: 'Mention `uv lock --check` in CI; bootstrap.sh no longer uses --frozen',
        diff: '@@ -9,6 +9,8 @@\n ## Fix\n Run `uv lock` **without** `--upgrade`, then commit uv.lock.\n+CI fails early at `uv lock --check` (ci.yml:31) when the lock is out of date.\n-`scripts/bootstrap.sh` fails the same way.\n+`scripts/bootstrap.sh` no longer passes `--frozen`: only CI hits this.',
      },
      error: 'The agent could not answer: the Claude usage limit is reached. It resets at 18:40.',
    },
  };

  window.BRAIN = {
    today: '2026-12-14',
    notes,
    together,
    chats,
    repos: ['acme/app', 'acme/billing', 'acme/docs-site', 'acme/monolith', 'acme/new-service'],
    pendingCount: 3,
    errorPayload: { status: 503, error: 'index_locked', detail: 'The brain index is rebuilding (.index.db is locked by the librarian). Try again in a few seconds.', request_id: 'req_7f3a9c0e' },
    missingNoteId: 'repos/acme/app/gotchas/vite-hmr-websocket',
  };
})();
