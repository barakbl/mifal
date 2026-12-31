// The homepage's second set of screenshots (docs/site.md): the brain map, the design studio, the board manager, the
// daily, triage, toggles and the safety net. Used by site-shots.ts after the board shots are saved: the setup below adds
// tickets, a design workflow and manager problems, which would change those. Everything shown is invented (acme/orbit,
// maya, noam, dana, sam); what fake mode cannot produce is drawn over mocked answers with `page.route`.
import fs from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import type { Page } from '@playwright/test'

export interface Demo {
  base: string
  /** `<base>/api/repos/<repo>` */
  api: string
  repo: string
  repoDir: string
  home: string
  brainDir: string
  server: string
  slug: string
  /** poll until truthy, with a deadline (site-shots.ts) */
  until: <T>(what: string, fn: () => Promise<T | false | null | undefined>, timeoutMs?: number) => Promise<T>
}

export type Save = (page: Page, name: string, scheme: string, clip?: { x: number; y: number; width: number; height: number }) => Promise<void>
export type Settle = (page: Page) => Promise<void>

// past the fake GitHub's first pull request numbers (PRs and issues share one sequence on GitHub)
export const DESIGN_ISSUE = 18
/** "Upgrade to Node 22": its Coder fails, and the board manager proposes what to do. */
export const FAILING_ISSUE = 10
const DAY = 24 * 3600 * 1000

/** Rules for the fake agent script, put before the default ones. */
export const FAKE_AGENT_RULES = `  - match: {node: "Studio: build"}
  - match: {issue: ${FAILING_ISSUE}, role: coder}
    error: "npm ci failed: node-gyp 9.4.0 does not build on Node 22 (gyp ERR! stack Error: not found: make)"
  - match: {issue: ${FAILING_ISSUE}, role: manager}
    cost_usd: 0.03
    structured:
      analysis: "The Coder stopped while npm ci ran: the lockfile still pins node-gyp 9.4, which cannot build the native sqlite3 module on Node 22. The upgrade itself is fine; the dependency has to move first. A resume would run the same install and fail the same way."
      options:
        - {action: retry_scratch, params: {}, label: "Start again from scratch", why: "The Planner sees the failure and plans the node-gyp bump before the Node upgrade."}
        - {action: open_ticket, params: {title: "Bump node-gyp and sqlite3 before the Node 22 upgrade", body: "node-gyp 9.4 does not build on Node 22. Move to node-gyp 10 and sqlite3 5.1.7 first."}, label: "Open a ticket for the dependency bump", why: "Keeps this ticket small; #10 waits for the bump."}
        - {action: resume, params: {}, label: "Resume the run", why: "Only worth it if the install failure was a network flake."}
      recommended: 0
      confidence: 0.86
      escalate: false
  - match: {issue: ${DESIGN_ISSUE}, role: manager}
    cost_usd: 0.02
    structured:
      analysis: "The design run is parked in the studio with both options built. It needs a person to pick one; nothing is stuck and no budget is being spent while it waits."
      options:
        - {action: wait, params: {minutes: 180, for: "a pick between the two options"}, label: "Wait for the pick", why: "The studio keeps the options; the run resumes when one is picked."}
        - {action: open_ticket, params: {title: "Pick an option for the orbit detail page", body: "Compare the dense table and the cards with a drawer in the studio."}, label: "Open a reminder ticket", why: "Puts the pick on the board for dana."}
      recommended: 0
      confidence: 0.9
      escalate: false
  - match: {role: manager}
    cost_usd: 0.02
    structured:
      analysis: "The pull request passed its checks and the reviewers approved it. Merging is off for this repo, so it waits for your review; nothing is wrong with the run."
      options:
        - {action: wait, params: {minutes: 120, for: "the owner's review of the pull request"}, label: "Wait for my review", why: "Nothing to fix; the PR is ready."}
        - {action: send_back, params: {note: "Add a test for the edge case the reviewer named."}, label: "Send back for one more test", why: "Only if you want the reviewer's suggestion in this PR."}
      recommended: 0
      confidence: 0.92
      escalate: false
`

const BRIEF = `# Orbit detail page
<!-- has-ui: true -->

## Goals
- See everything about one orbit on one page
- Rename an orbit or hand it over without leaving the page

## Users
- Operators who check an orbit's health
- Owners who rename or hand over an orbit

## Screens
- **Detail**: status, owner, recent runs and webhooks of one orbit
  - Loading
  - Empty
  - Error
- **Edit**: the name and owner form
  - Saving

## Data shown
- Name, status, owner, region, created
- The last runs with their result and duration

## Constraints
- Works on a phone
- Same tokens as the orbit list

## Out of scope
- Deleting an orbit

## Open questions
- Who may hand an orbit over to another team?
`

// ---- the brain ----------------------------------------------------------------------------------------------------

interface SeedNote {
  path: string; type: string; kind?: string; title: string; body: string
  /** days ago */
  verified: number; updated: number
  team?: boolean; why?: string; solves?: string; paths?: string[]
  /** 0, 1, 2: which of the three merges brought it (older first) */
  commit: number
}

const NOTES: SeedNote[] = [
  { path: '_hub', type: 'hub', title: 'acme/orbit hub', verified: 3, updated: 3, team: true, commit: 0, body: `A web app to manage orbits: a React UI in \`web/\` (Vite, TypeScript) and a Node API in \`api/\` (Fastify, Postgres). Read [[how-to-run]] first.

## Commands
- Install: \`npm ci\` at the root (workspaces). Then [[seed-the-database-before-api-tests]].
- Tests: \`npm test\`; the e2e suite needs Chromium: [[install-chromium-before-e2e]]
- Dev: \`npm run dev\` starts the API on 3000 and the UI on 5173: [[dev-server-port-fallback]]

## Map
- API routes live in \`api/src/routes/\`, one file per resource. Errors: [[api-errors-are-problem-json]]. Lists: [[list-endpoints-use-cursors]]
- UI features live in \`web/src/features/<area>/\`. Strings: [[ui-strings-in-locale-files]]. Filters: [[filters-live-in-the-url]]
- Webhooks: [[verify-webhook-signatures-on-the-raw-body]], [[webhook-retries-back-off-with-jitter]]

## Decisions
- [[postgres-for-orbit-data]], [[client-rendered-spa]], [[new-features-behind-a-flag]]` },
  { path: 'how-to-run', type: 'how-to-run', title: 'How to run acme/orbit', verified: 3, updated: 3, commit: 0, paths: ['package.json', 'docker-compose.yml'], body: `1. \`docker compose up -d db\` (Postgres 16 on 5432)
2. \`npm ci\`
3. \`npm run db:migrate && npm run db:seed\`: see [[seed-the-database-before-api-tests]]
4. \`npm run dev\`, then open http://localhost:5173
5. \`npm test\` runs the unit tests; \`npm run e2e\` the browser tests ([[install-chromium-before-e2e]])

Dates in tests assume UTC: [[date-tests-assume-utc]].` },
  { path: 'gotchas/dev-server-port-fallback', type: 'gotcha', kind: 'environment', title: 'The dev server moves to 5174 when 5173 is taken', verified: 12, updated: 12, commit: 1, paths: ['web/vite.config.ts'], why: 'Two runs side by side opened the wrong app.', solves: 'The e2e tests read the port from the Vite output instead of assuming 5173.', body: 'Vite silently picks the next free port. The e2e config reads `PORT` from the dev server output; never hard-code 5173. See [[how-to-run]].' },
  { path: 'gotchas/install-chromium-before-e2e', type: 'gotcha', kind: 'test-howto', title: 'Install Chromium once before the e2e tests', verified: 20, updated: 20, team: true, commit: 1, paths: ['web/playwright.config.ts'], why: 'The first e2e run of every new worktree failed.', solves: 'One command before the suite: `npx playwright install chromium`.', body: '`npm run e2e` fails with "Executable doesn\'t exist" on a fresh checkout. Run `npx playwright install chromium` once. Part of [[how-to-run]].' },
  { path: 'gotchas/seed-the-database-before-api-tests', type: 'gotcha', kind: 'test-howto', title: 'Seed the database before the API tests', verified: 9, updated: 9, team: true, commit: 1, paths: ['api/test/setup.ts', 'api/db/seed.ts'], why: 'API tests failed with "relation orbits does not exist".', solves: 'Migrate and seed first; the setup file does not.', body: 'The API tests expect the seeded rows (three orbits, two owners). `npm run db:migrate && npm run db:seed` before `npm test -w api`. The cursor tests rely on the seed order: [[list-endpoints-use-cursors]].' },
  { path: 'gotchas/date-tests-assume-utc', type: 'gotcha', kind: 'flaky-test', title: 'Date tests fail outside UTC', verified: 30, updated: 30, commit: 1, paths: ['web/src/lib/format.test.ts'], why: 'The export date tests failed on a laptop in Europe/Berlin.', solves: 'The test script sets `TZ=UTC`.', body: '`format.test.ts` compares formatted dates. The `test` script sets `TZ=UTC`; running vitest directly needs it too. Exports use ISO dates: [[export-dates-are-iso-8601]].' },
  { path: 'gotchas/verify-webhook-signatures-on-the-raw-body', type: 'gotcha', kind: 'architecture', title: 'Verify webhook signatures on the raw body', verified: 6, updated: 6, team: true, commit: 1, paths: ['api/src/routes/webhooks.ts'], why: 'Every signed delivery was rejected after the JSON parser change.', solves: 'The webhook route keeps the raw buffer for the HMAC check.', body: 'Fastify parses JSON before the handler, and a re-serialised body never matches the HMAC. The webhook route registers its own content parser that keeps `rawBody`. Retries: [[webhook-retries-back-off-with-jitter]].' },
  { path: 'gotchas/node-18-needs-the-fetch-polyfill', type: 'gotcha', kind: 'environment', title: 'Node 18 in CI needs the fetch polyfill', verified: 140, updated: 140, commit: 0, paths: ['.github/workflows/ci.yml'], body: 'CI still runs Node 18, where `fetch` in the API tests needs `undici`. Drop this once CI runs Node 22 (#10). See [[how-to-run]].' },
  { path: 'gotchas/csv-exports-need-a-bom', type: 'gotcha', kind: 'convention', title: 'Excel needs a BOM in CSV exports', verified: 2, updated: 2, commit: 2, paths: ['web/src/features/export/csv.ts'], why: 'Names with accents showed as garbage in Excel.', solves: 'The CSV starts with a UTF-8 BOM.', body: 'Excel reads a CSV without a BOM as Windows-1252. `csv.ts` writes `\\uFEFF` first. Dates: [[export-dates-are-iso-8601]].' },
  { path: 'conventions/api-errors-are-problem-json', type: 'convention', kind: 'convention', title: 'API errors are problem+json', verified: 15, updated: 15, team: true, commit: 1, paths: ['api/src/errors.ts'], body: 'Every error answers `application/problem+json` with `type`, `title`, `status` and `detail`, built by `errors.ts`. The UI shows `detail`. Lists: [[list-endpoints-use-cursors]].' },
  { path: 'conventions/list-endpoints-use-cursors', type: 'convention', kind: 'convention', title: 'List endpoints paginate with a cursor', verified: 8, updated: 8, team: true, commit: 1, paths: ['api/src/routes/orbits.ts'], body: '`limit` (default 50, max 200) and an opaque `cursor`; the answer has `next_cursor` (null at the end). No offsets: the list changes while you page. See [[api-errors-are-problem-json]].' },
  { path: 'conventions/ui-strings-in-locale-files', type: 'convention', kind: 'convention', title: 'UI strings go in the locale files', verified: 25, updated: 25, commit: 1, paths: ['web/src/locales/en.json'], body: 'No literal text in components: `t(\'orbits.empty\')` with the string in `locales/en.json`. Tests query by role and the English string. Filters: [[filters-live-in-the-url]].' },
  { path: 'conventions/new-features-behind-a-flag', type: 'convention', kind: 'decision', title: 'New features ship behind a flag', verified: 18, updated: 18, commit: 1, paths: ['web/src/config/flags.ts'], body: 'A feature that takes more than one PR starts behind a flag in `config/flags.ts`, off in production until the last PR merges. Part of [[client-rendered-spa]].' },
  { path: 'conventions/export-dates-are-iso-8601', type: 'convention', kind: 'convention', title: 'Export dates are ISO 8601', verified: 1, updated: 1, commit: 2, paths: ['web/src/features/export/csv.ts'], why: 'Exports showed dates in three formats (#6).', solves: 'One format, `YYYY-MM-DD`, everywhere.', body: 'Every export writes dates as `YYYY-MM-DD` and times as UTC ISO 8601. See [[csv-exports-need-a-bom]] and [[date-tests-assume-utc]].' },
  { path: 'decisions/postgres-for-orbit-data', type: 'decision', kind: 'decision', title: 'Postgres, not a document store, for orbit data', verified: 120, updated: 120, team: true, commit: 0, paths: ['api/db/schema.sql'], body: 'Orbits, owners and runs are relational and reported on with joins. Chosen over a document store in the first month. Lists page with cursors: [[list-endpoints-use-cursors]].' },
  { path: 'decisions/webhook-retries-back-off-with-jitter', type: 'decision', kind: 'decision', title: 'Webhook retries back off with jitter', verified: 2, updated: 2, commit: 2, paths: ['api/src/webhooks/retry.ts'], why: 'Failed deliveries were dropped (#2).', solves: 'Five retries over an hour, exponential with full jitter.', body: 'A 5xx or a timeout retries after 1, 4, 10, 20 and 30 minutes, each with full jitter, then the delivery is marked failed. Signatures: [[verify-webhook-signatures-on-the-raw-body]].' },
  { path: 'decisions/filters-live-in-the-url', type: 'decision', kind: 'decision', title: 'Filters live in the URL', verified: 10, updated: 10, commit: 1, paths: ['web/src/features/orbits/useFilters.ts'], body: 'List filters and the search text are query parameters (`useFilters`), so a link or a reload keeps them. Strings: [[ui-strings-in-locale-files]].' },
  { path: 'decisions/client-rendered-spa', type: 'decision', kind: 'decision', title: 'The app stays a client-rendered SPA', verified: 45, updated: 45, commit: 0, paths: ['web/vite.config.ts'], body: 'Everything is behind a login, so server rendering buys nothing. Vite builds static files served by the API. See [[new-features-behind-a-flag]].' },
  { path: 'decisions/sign-in-rate-limit', type: 'decision', kind: 'decision', title: 'Sign-in is limited per IP', verified: 4, updated: 4, commit: 2, paths: ['api/src/routes/auth.ts'], body: '5 attempts a minute per IP, then 429 with `Retry-After` (#7). The limiter keeps its counters in Postgres: [[postgres-for-orbit-data]]. Errors: [[api-errors-are-problem-json]].' },
]
const MERGES = [
  { days: 40, msg: 'Merge the brain: 5 notes from the explorer' },
  { days: 8, msg: 'Merge the brain: 11 notes from runs #9, #11 and #12' },
  { days: 1, msg: 'Merge the brain: 4 notes from runs #2, #6 and #7' },
]
/** The note whose side panel is open in the brain map shot. */
const MAP_NOTE = 'gotchas/verify-webhook-signatures-on-the-raw-body'

/** Which notes past steps opened and cited; other notes were only shown (never opened) or are new. */
const USE: { ticket: number; seq: number; step: string; days: number; opened: string[]; cited: string[] }[] = [
  { ticket: 9, seq: 1, step: '02-planner', days: 9, opened: ['_hub', 'how-to-run', 'gotchas/install-chromium-before-e2e'], cited: ['how-to-run'] },
  { ticket: 9, seq: 1, step: '05-coder', days: 9, opened: ['how-to-run', 'gotchas/seed-the-database-before-api-tests', 'gotchas/install-chromium-before-e2e'], cited: ['gotchas/seed-the-database-before-api-tests'] },
  { ticket: 11, seq: 1, step: '02-planner', days: 7, opened: ['_hub', 'decisions/filters-live-in-the-url', 'conventions/ui-strings-in-locale-files'], cited: ['decisions/filters-live-in-the-url'] },
  { ticket: 11, seq: 1, step: '05-coder', days: 7, opened: ['decisions/filters-live-in-the-url', 'gotchas/dev-server-port-fallback', 'conventions/ui-strings-in-locale-files', 'conventions/new-features-behind-a-flag'], cited: [] },
  { ticket: 12, seq: 1, step: '05-coder', days: 5, opened: ['_hub', 'how-to-run', 'gotchas/dev-server-port-fallback', 'gotchas/date-tests-assume-utc', 'decisions/client-rendered-spa'], cited: ['gotchas/date-tests-assume-utc'] },
  { ticket: 12, seq: 1, step: '08-code-review', days: 5, opened: ['conventions/api-errors-are-problem-json', 'conventions/list-endpoints-use-cursors'], cited: ['conventions/api-errors-are-problem-json'] },
  { ticket: 2, seq: 1, step: '02-planner', days: 3, opened: ['_hub', MAP_NOTE, 'decisions/webhook-retries-back-off-with-jitter'], cited: [MAP_NOTE] },
  { ticket: 2, seq: 1, step: '05-coder', days: 3, opened: [MAP_NOTE, 'conventions/api-errors-are-problem-json'], cited: [MAP_NOTE] },
  { ticket: 3, seq: 1, step: '02-planner', days: 2, opened: ['_hub', 'conventions/list-endpoints-use-cursors', 'conventions/api-errors-are-problem-json', 'decisions/postgres-for-orbit-data'], cited: ['conventions/list-endpoints-use-cursors'] },
  { ticket: 6, seq: 1, step: '02-planner', days: 1, opened: ['how-to-run', 'gotchas/csv-exports-need-a-bom', 'gotchas/date-tests-assume-utc'], cited: ['gotchas/csv-exports-need-a-bom'] },
  { ticket: 7, seq: 1, step: '02-planner', days: 1, opened: ['_hub', 'decisions/sign-in-rate-limit', 'conventions/api-errors-are-problem-json', MAP_NOTE], cited: ['decisions/sign-in-rate-limit'] },
]

const isoDay = (daysAgo: number) => new Date(Date.now() - daysAgo * DAY).toISOString().slice(0, 10)
const noteId = (slug: string, p: string) => `repos/${slug}/${p}`

/** Write the notes into the vault's main branch in three dated merges and build its index. Run before the server starts. */
export function seedBrain(d: Pick<Demo, 'server' | 'brainDir' | 'slug' | 'home'>) {
  const commits = MERGES.map((m, i) => ({
    msg: m.msg,
    date: new Date(Date.now() - m.days * DAY).toISOString(),
    notes: NOTES.filter((n) => n.commit === i).map((n) => ({
      id: noteId(d.slug, n.path),
      meta: {
        type: n.type, ...(n.kind ? { kind: n.kind } : {}), repos: [d.slug],
        sources: n.type === 'hub' ? [] : [`runs/${isoDay(n.updated)}-${d.slug.replace('/', '-')}-${(n.title.length % 9) + 2}-1`],
        verified: isoDay(n.verified), updated: isoDay(n.updated), team: !!n.team,
        ...(n.why ? { why: n.why } : {}), ...(n.solves ? { solves: n.solves } : {}),
        ...(n.paths ? { paths: n.paths, evidence: n.paths.map((p) => `${p}:1`) } : {}),
      },
      body: `# ${n.title}\n\n${n.body}\n`,
    })),
  }))
  const py = `import json, os, sys
from mifal import brain, brain_index
v = brain.Vault(brain.brain_dir()).ensure()
for c in json.loads(sys.argv[1]):
    for n in c['notes']:
        f = v.path / (n['id'] + '.md')
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(brain.make_note(n['meta'], n['body']), encoding='utf-8')
    os.environ['GIT_AUTHOR_DATE'] = os.environ['GIT_COMMITTER_DATE'] = c['date']
    v._commit_all(c['msg'])
brain_index.rebuild(v)
`
  execFileSync('uv', ['run', 'python', '-c', py, JSON.stringify(commits)], {
    cwd: d.server, stdio: 'inherit', env: { ...process.env, MIFAL_BRAIN_DIR: d.brainDir, MIFAL_HOME: d.home },
  })
}

/** Usage records of past steps (`brain.json` in step folders, dated), then the counters rebuilt from them. */
function seedBrainUse(d: Demo) {
  const all = NOTES.map((n) => noteId(d.slug, n.path))
  // the notes no step opened: shown in prompts (so "never opened"), except the newest ones
  const fresh = new Set(NOTES.filter((n) => n.updated <= 2).map((n) => noteId(d.slug, n.path)))
  for (const u of USE) {
    const dir = path.join(d.repoDir, '.mifal', 'runtime', String(u.ticket), 'runs', String(u.seq), 'steps', u.step)
    fs.mkdirSync(dir, { recursive: true })
    const file = path.join(dir, 'brain.json')
    const opened = u.opened.map((p) => noteId(d.slug, p))
    const data = { shown: all.filter((id) => !fresh.has(id)), inlined: [], opened, cited: u.cited.map((p) => noteId(d.slug, p)), searches: 1 }
    fs.writeFileSync(file, JSON.stringify(data, null, 1))
    const t = new Date(Date.now() - u.days * DAY)
    fs.utimesSync(file, t, t)
  }
  // what `mifal brain rebuild-usage` does (that command builds its Project without the config and fails)
  const py = `import sys
from pathlib import Path
from mifal import brain
from mifal.config import load_project
from mifal.db import create_tables, make_engine
from mifal.runtime import brain_usage
from mifal.runtime.paths import RuntimePaths
project = load_project(sys.argv[1], home=Path(sys.argv[2]))
engine = make_engine(project.mifal_dir / "mifal.db")
create_tables(engine)
print("counted", brain_usage.rebuild(engine, RuntimePaths(project).root, brain.brain_dir()), "steps")
`
  execFileSync('uv', ['run', 'python', '-c', py, d.repoDir, d.home], {
    cwd: d.server, stdio: 'inherit', env: { ...process.env, MIFAL_FAKE: '1', MIFAL_BRAIN_DIR: d.brainDir, MIFAL_HOME: d.home },
  })
}

// ---- setup --------------------------------------------------------------------------------------------------------

async function call(d: Demo, method: string, url: string, data?: unknown): Promise<Response> {
  return fetch(url.startsWith('http') ? url : `${d.api}${url}`, {
    method, headers: { 'content-type': 'application/json', origin: d.base }, body: data === undefined ? undefined : JSON.stringify(data),
  })
}
async function ok(d: Demo, method: string, url: string, data?: unknown): Promise<unknown> {
  const res = await call(d, method, url, data)
  if (!res.ok) throw new Error(`${method} ${url}: ${res.status} ${await res.text()}`)
  return res.status === 204 ? null : res.json()
}
/** Move a ticket on its board. The demo's authors are not the account mifal runs as, so the server first asks the owner to read the
 *  text (409 `author_confirm`, docs/security.md); the answer is the one the UI sends after the owner's OK. */
export async function moveTicket(base: string, repo: string, n: number, to: { to: string; workflow: string }): Promise<void> {
  const move = (body: unknown) => fetch(`${base}/api/repos/${repo}/issues/${n}/move`, {
    method: 'POST', headers: { 'content-type': 'application/json', origin: base }, body: JSON.stringify(body),
  })
  let res = await move(to)
  if (res.status === 409) {
    const asked = (await res.clone().json()) as { code?: string; tickets?: { number: number; text_sha: string }[] }
    if (asked.code === 'author_confirm') res = await move({ ...to, ok_texts: Object.fromEntries((asked.tickets ?? []).map((t) => [t.number, t.text_sha])) })
  }
  if (!res.ok) throw new Error(`move #${n}: ${res.status} ${await res.text()}`)
}
const getJson = async <T,>(d: Demo, url: string): Promise<T> => (await ok(d, 'GET', url)) as T

/** The Ideas board: one-line ideas from every channel, a few grown into briefs, one already a ticket. */
const IDEAS: { text: string; source: string; detail?: string; tags: string[]; maturity?: string; status?: string; brief?: string; ticket?: number }[] = [
  { text: 'Share an orbit with a read-only link', source: 'telegram', detail: 'voice note', tags: ['ui'] },
  { text: 'Weekly email digest of the orbits that changed', source: 'cli', tags: ['email'] },
  { text: 'Offline mode for the phone view', source: 'header', tags: ['ui', 'mobile'] },
  { text: 'Undo for bulk delete', source: 'run', detail: 'run #4 · reviewer finding', tags: ['ui'], maturity: 'shaping', status: 'needs_you',
    brief: '## Problem\n\nA bulk delete cannot be taken back.\n\n## Open questions\n\n- How long does the undo window stay open?\n' },
  { text: 'Import orbits from a CSV file', source: 'claude', detail: 'export work', tags: ['import'], maturity: 'shaping',
    brief: '## Problem\n\nTeams keep their orbits in spreadsheets and type them in again.\n' },
  { text: 'Saved filters on the orbit list', source: 'page', tags: ['ui'], maturity: 'ready',
    brief: '## Problem\n\nPeople rebuild the same filter every morning.\n\n## Shape of a solution\n\nName a filter, pin it above the list.\n' },
  { text: 'A public status page for the API', source: 'surprise', tags: ['api'], maturity: 'ready',
    brief: '## Problem\n\nUsers ask in chat whether the API is down.\n' },
  { text: 'Keyboard shortcuts for the grid', source: 'telegram', tags: ['accessibility'], maturity: 'in_work', ticket: 11,
    brief: '## Problem\n\nThe grid needs a mouse.\n' },
]

async function seedIdeas(d: Demo) {
  for (const i of IDEAS) {
    const { idea } = (await ok(d, 'POST', '/ideas', { text: i.text, tags: i.tags, source_kind: i.source, source_detail: i.detail ?? '' })) as { idea: { id: number } }
    if (i.brief) await ok(d, 'PUT', `/ideas/${idea.id}/brief`, { text: i.brief })
    if (i.maturity || i.status || i.ticket) {
      await ok(d, 'PATCH', `/ideas/${idea.id}`, { maturity: i.maturity, status: i.status, ...(i.ticket ? { ticket_number: i.ticket } : {}) })
    }
  }
}

function addIssue(d: Demo, number: number, title: string, body: string, labels: string[], author: string) {
  const file = path.join(d.repoDir, '.mifal', 'runtime', 'fake-github.json')
  const s = JSON.parse(fs.readFileSync(file, 'utf-8')) as { issues: { number: number }[] }
  if (s.issues.some((i) => i.number === number)) return
  const now = new Date(Date.now() - 3 * 3600 * 1000).toISOString()
  s.issues.push({
    number, title, body, state: 'open', url: `https://github.com/${d.slug}/issues/${number}`, author, labels, assignees: [],
    comments_count: 0, created_at: now, updated_at: now, comments: [],
  } as { number: number })
  fs.writeFileSync(file, JSON.stringify(s, null, 2))
}

/** Bring the demo into the states the extra shots show. Returns the id of the finished daily. */
export async function setupExtras(d: Demo): Promise<{ daily: number }> {
  // room for every run: #6 (queued so far), the failing #10 and the design run
  const settings = await getJson<Record<string, unknown>>(d, `${d.base}/api/settings`)
  await ok(d, 'PUT', `${d.base}/api/settings`, { ...settings, max_concurrent_total: 10 })
  const repo = await getJson<{ overrides: Record<string, unknown> }>(d, '/settings')
  await ok(d, 'PUT', '/settings', {
    ...repo.overrides, max_concurrent: 10,
    // the board manager watches the board; its proposals wait for the owner (nothing runs by itself in the shot)
    manager: { ...(repo.overrides.manager as object), enabled: true, levels: { resume: 'suggest', retry_scratch: 'suggest', open_ticket: 'suggest' } },
  })
  seedBrainUse(d)

  // the design ticket: a design workflow, the run parked at the studio, an approved brief and two options built
  addIssue(d, DESIGN_ISSUE, 'Design the orbit detail page', 'One page per orbit: status, owner, recent runs and webhooks, with an edit form.', ['design'], 'dana')
  await ok(d, 'POST', '/workflows', { id: 'design', name: 'Feature design', description: 'Design a feature before it is built', type: 'design', source: 'template' })
  await d.until('the design workflow to be active', async () => (await call(d, 'PUT', '/workflows/design/active', { version: 1 })).ok, 30_000)
  await d.until(`#${DESIGN_ISSUE} to move into the design workflow`, async () => moveTicket(d.base, d.repo, DESIGN_ISSUE, { to: 'ready', workflow: 'design' }).then(() => true, () => false), 60_000)
  // the failing ticket: its run fails at the Coder and the manager proposes what to do
  await moveTicket(d.base, d.repo, FAILING_ISSUE, { to: 'ready', workflow: 'default' })

  await d.until('the design run to park at the studio', async () => {
    const res = await call(d, 'GET', `/issues/${DESIGN_ISSUE}/design`)
    return res.ok && ((await res.json()) as { status: string }).status === 'waiting'
  })
  await ok(d, 'POST', `/issues/${DESIGN_ISSUE}/design/brief/approve`, { markdown: BRIEF, has_ui: true })
  await ok(d, 'POST', `/issues/${DESIGN_ISSUE}/design/options`, { options: [
    { name: 'Dense table', direction: 'Everything in one compact page: a status header, then the runs and webhooks as sortable tables.' },
    { name: 'Cards and drawer', direction: 'Status and owner as cards; runs and webhooks open in a side drawer.' },
  ] })
  await d.until('both design options to be built', async () => {
    for (const k of ['a', 'b']) {
      const o = await getJson<{ versions: unknown[]; building: unknown; finishing: boolean }>(d, `/issues/${DESIGN_ISSUE}/design/options/${k}`)
      if (o.versions.length === 0 || o.building || o.finishing) return false
    }
    return true
  }, 180_000)

  await d.until('the manager to propose a decision', async () => {
    const problems = await getJson<{ state: string; ticket: number | null }[]>(d, '/manager/problems')
    return problems.some((p) => p.ticket === FAILING_ISSUE && p.state === 'waiting_owner')
  }, 120_000)

  await seedIdeas(d)

  // the daily: every agent with work reports, then the summary and the action items
  const daily = (await ok(d, 'POST', '/dailies', { user_id: 'maya-demo', name: 'maya' })) as { id: number }
  await d.until('the daily to finish', async () => (await getJson<{ status: string }>(d, `/dailies/${daily.id}`)).status === 'done', 120_000)
  return { daily: daily.id }
}

// ---- shots --------------------------------------------------------------------------------------------------------

type Shot = (page: Page, d: Demo, scheme: string, dailyId: number, save: Save, settle: Settle) => Promise<void>

/** The extra shots, in order; each leaves the page without routes. */
const SHOTS: Record<string, Shot> = {
  // the brain map: the cluster overview of the notes with their health (stale, never opened) and the links between types
  async brainmap(page, d, scheme, _daily, save, settle) {
    await page.goto(`${d.base}/r/${d.repo}/knowledge?view=map`)
    await page.locator('[data-testid="map-bubble"][data-cluster="gotcha"]').waitFor({ state: 'visible', timeout: 30_000 })
    await settle(page)
    // the map's own strip (health, types, search, edges) at the top, under the sticky header, and the whole canvas
    await page.evaluate(() => {
      const strip = document.querySelector('[data-testid="map-toolbar"]')?.parentElement ?? document.body
      window.scrollTo(0, strip.getBoundingClientRect().top + window.scrollY - 72)
    })
    await settle(page)
    await save(page, 'brainmap', scheme)
  },
  // the design studio on its Build step: both options built, side by side
  async studio(page, d, scheme, _daily, save, settle) {
    await mockDemos(page, d)
    await page.goto(`${d.base}/r/${d.repo}/design/${DESIGN_ISSUE}?step=build`)
    await page.getByTestId('option-card-a').waitFor({ state: 'visible', timeout: 30_000 })
    await page.getByTestId('option-card-b').waitFor({ state: 'visible', timeout: 30_000 })
    await settle(page)
    await fullPage(page, settle, async () => save(page, 'studio', scheme))
    await page.unrouteAll({ behavior: 'ignoreErrors' })
  },
  // the board manager's proposals in the inbox
  async manager(page, d, scheme, _daily, save, settle) {
    await mockInbox(page)
    await page.goto(`${d.base}/inbox`)
    await page.getByTestId('manager-options').first().waitFor({ state: 'visible', timeout: 30_000 })
    await settle(page)
    // end under the second card (the inbox's list goes on below)
    const second = await page.getByTestId('manager-options').nth(1).locator('xpath=ancestor::li[1]').boundingBox().catch(() => null)
    await save(page, 'manager', scheme, second ? { x: 0, y: 0, width: 1440, height: Math.min(900, Math.ceil(second.y + second.height + 5)) } : undefined)
    await page.unrouteAll({ behavior: 'ignoreErrors' })
  },
  // the Ideas board, grouped by maturity
  async ideas(page, d, scheme, _daily, save, settle) {
    await page.goto(`${d.base}/r/${d.repo}/ideas`)
    await page.getByTestId('idea-card').nth(IDEAS.length - 1).waitFor({ state: 'visible', timeout: 30_000 })
    await settle(page)
    await save(page, 'ideas', scheme)
  },
  // the finished daily
  async daily(page, d, scheme, dailyId, save, settle) {
    await mockDaily(page, d)
    await page.goto(`${d.base}/r/${d.repo}/dailies/${dailyId}`)
    await page.getByTestId('daily-summary-text').waitFor({ state: 'visible', timeout: 30_000 })
    await settle(page)
    await save(page, 'daily', scheme)
    await page.unrouteAll({ behavior: 'ignoreErrors' })
  },
  async toggles(page, d, scheme, _daily, save, settle) {
    await mockToggles(page, d)
    await page.goto(`${d.base}/toggles`)
    await page.locator('[data-testid^="toggle-cleanup-acme"]').first().waitFor({ state: 'visible', timeout: 30_000 })
    await settle(page)
    await fullPage(page, settle, async () => save(page, 'toggles', scheme))
    await page.unrouteAll({ behavior: 'ignoreErrors' })
  },
  async triage(page, d, scheme, _daily, save, settle) {
    // one ticket's triage: Haiku's board with its reason and confidence, and the runner-up
    await mockTriage(page, d)
    await page.goto(`${d.base}/r/${d.repo}/triage/34`)
    await page.getByText('Haiku suggests').waitFor({ state: 'visible', timeout: 30_000 })
    await settle(page)
    await save(page, 'triage', scheme)
    await page.unrouteAll({ behavior: 'ignoreErrors' })
  },
  async net(page, d, scheme, _daily, save, settle) {
    await mockNet(page, d)
    await page.goto(`${d.base}/r/${d.repo}/net/${NET_ISSUE}`)
    await page.getByTestId('net-program').waitFor({ state: 'visible', timeout: 30_000 })
    await settle(page)
    await fullPage(page, settle, async () => save(page, 'net', scheme))
    await page.unrouteAll({ behavior: 'ignoreErrors' })
  },
}

/** The whole page in one shot: a viewport as tall as its main content (at most 1400 px), then back to 900. */
async function fullPage(page: Page, settle: Settle, shoot: () => Promise<void>) {
  await page.setViewportSize({ width: 1440, height: 1400 })
  await settle(page)
  const height = await page.evaluate(() => Math.ceil(document.querySelector('main')!.getBoundingClientRect().bottom + window.scrollY))
  await page.setViewportSize({ width: 1440, height: Math.max(900, Math.min(1400, height)) })
  await page.evaluate(() => window.scrollTo(0, 0))
  await settle(page)
  await shoot()
  await page.setViewportSize({ width: 1440, height: 900 })
}

export async function shootExtras(page: Page, d: Demo, scheme: string, dailyId: number, save: Save, settle: Settle) {
  for (const shot of Object.values(SHOTS)) await shot(page, d, scheme, dailyId, save, settle)
}

/** The manager's proposal for the failed run first, then the design run's; the three PRs that wait for a review say
 *  the same thing, so one of them is enough. */
async function mockInbox(page: Page) {
  await page.route('**/api/attention', async (route) => {
    try {
      const res = await route.fetch()
      const list = (await res.json()) as { items: { kind: string; issue_number: number | null }[]; counts: { total: number; by_kind: Record<string, number>; by_repo: Record<string, number> } }
      const rank = (n: number | null) => [FAILING_ISSUE, DESIGN_ISSUE, 4].indexOf(n ?? -1)
      const manager = list.items.filter((i) => i.kind === 'manager' && rank(i.issue_number) >= 0).sort((a, b) => rank(a.issue_number) - rank(b.issue_number))
      const dropped = list.items.filter((i) => i.kind === 'manager').length - manager.length
      // the inbox puts the longest waiting first
      manager.forEach((i, k) => { (i as { since?: string }).since = new Date(Date.now() - [26, 12, 7][k] * 60_000).toISOString() })
      list.items = [...manager, ...list.items.filter((i) => i.kind !== 'manager')]
      list.counts.total -= dropped
      list.counts.by_kind.manager -= dropped
      for (const k of Object.keys(list.counts.by_repo)) list.counts.by_repo[k] -= dropped
      await route.fulfill({ response: res, json: list })
    } catch {
      /* the page closed while the request was in flight */
    }
  })
}

/** The fake designer writes a bare page per option; the shot shows what a designer's demo looks like instead. */
async function mockDemos(page: Page, d: Demo) {
  await page.route(`**/api/repos/${d.repo}/issues/${DESIGN_ISSUE}/design/demo/*/*/index.html*`, async (route) => {
    const option = new URL(route.request().url()).pathname.split('/').at(-3) ?? 'a'
    await route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: option === 'a' ? DEMO_TABLE : DEMO_CARDS })
  })
}

const DEMO_CSS = `:root{--bg:#f7f7fb;--card:#fff;--ink:#16161d;--mute:#6b6b7b;--line:#e4e4ee;--brand:#5b5bd6;--ok:#1f9d61;--bad:#d14343;--warn:#b7791f}
@media (prefers-color-scheme: dark){:root{--bg:#121218;--card:#1b1b24;--ink:#ececf3;--mute:#9a9aab;--line:#2b2b38;--brand:#8b8bf0;--ok:#43c38a;--bad:#f07070;--warn:#e0a84a}}
*{box-sizing:border-box}body{margin:0;font:12px/1.4 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--ink)}
.top{display:flex;align-items:center;gap:8px;padding:10px 14px;background:var(--card);border-bottom:1px solid var(--line)}
.top b{font-size:14px}.crumb{color:var(--mute)}.pill{border-radius:99px;padding:1px 8px;font-size:11px;font-weight:600}
.ok{background:color-mix(in srgb,var(--ok) 15%,transparent);color:var(--ok)}.bad{background:color-mix(in srgb,var(--bad) 15%,transparent);color:var(--bad)}
.warn{background:color-mix(in srgb,var(--warn) 18%,transparent);color:var(--warn)}
.btn{margin-left:auto;border:0;border-radius:6px;background:var(--brand);color:#fff;padding:5px 10px;font:inherit;font-weight:600}
.wrap{padding:12px 14px;display:grid;gap:10px}.muted{color:var(--mute)}`

const DEMO_TABLE = `<!doctype html><html><head><meta charset="utf-8"><title>Orbit detail</title><style>${DEMO_CSS}
.meta{display:grid;grid-template-columns:repeat(4,1fr);gap:1px;background:var(--line);border:1px solid var(--line);border-radius:8px;overflow:hidden}
.meta div{background:var(--card);padding:7px 9px}.meta span{display:block;color:var(--mute);font-size:10px;text-transform:uppercase;letter-spacing:.04em}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:8px;overflow:hidden}
th,td{text-align:left;padding:5px 9px;border-bottom:1px solid var(--line)}th{font-size:10px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em;font-weight:600}
td.n{text-align:right;font-variant-numeric:tabular-nums}h3{margin:2px 0 -4px;font-size:12px}</style></head>
<body data-screen="detail"><div class="top"><span class="crumb">Orbits /</span><b>orbit-eu-west</b><span class="pill ok">Healthy</span><button class="btn">Edit</button></div>
<div class="wrap"><div class="meta"><div><span>Owner</span>noam</div><div><span>Region</span>eu-west-1</div><div><span>Created</span>2026-03-14</div><div><span>Uptime</span>99.94%</div></div>
<h3>Recent runs</h3><table><tr><th>Run</th><th>Started</th><th>Result</th><th class="n">Duration</th></tr>
<tr><td>#482</td><td>09:12</td><td><span class="pill ok">passed</span></td><td class="n">4m 12s</td></tr>
<tr><td>#481</td><td>08:40</td><td><span class="pill bad">failed</span></td><td class="n">1m 03s</td></tr>
<tr><td>#480</td><td>yesterday</td><td><span class="pill ok">passed</span></td><td class="n">4m 30s</td></tr>
<tr><td>#479</td><td>yesterday</td><td><span class="pill warn">slow</span></td><td class="n">9m 48s</td></tr></table>
<h3>Webhooks</h3><table><tr><th>Endpoint</th><th>Last delivery</th><th class="n">Retries</th></tr>
<tr><td>hooks.acme.test/deploy</td><td><span class="pill ok">200</span></td><td class="n">0</td></tr>
<tr><td>hooks.acme.test/audit</td><td><span class="pill bad">503</span></td><td class="n">3</td></tr></table></div></body></html>`

const DEMO_CARDS = `<!doctype html><html><head><meta charset="utf-8"><title>Orbit detail</title><style>${DEMO_CSS}
.grid{display:grid;grid-template-columns:1.2fr 1fr;gap:10px}@media (max-width:640px){.grid{grid-template-columns:1fr}}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px}
.big{font-size:22px;font-weight:700;margin:2px 0}.row{display:flex;align-items:center;gap:8px;padding:6px 0;border-top:1px solid var(--line)}.row:first-of-type{border-top:0}
.av{width:26px;height:26px;border-radius:50%;background:var(--brand);color:#fff;display:grid;place-items:center;font-weight:700}
.spark{display:flex;align-items:flex-end;gap:3px;height:34px;margin-top:6px}.spark i{flex:1;background:var(--brand);opacity:.75;border-radius:2px}
.drawer{position:fixed;top:0;right:0;bottom:0;width:34%;background:var(--card);border-left:1px solid var(--line);box-shadow:-8px 0 24px rgba(0,0,0,.08);padding:12px}
.drawer h4{margin:0 0 8px;font-size:13px}.main{margin-right:34%}</style></head>
<body data-screen="detail"><div class="main"><div class="top"><b>orbit-eu-west</b><span class="pill ok">Healthy</span></div>
<div class="wrap"><div class="grid"><div class="card"><span class="muted">Uptime, 30 days</span><div class="big">99.94%</div>
<div class="spark"><i style="height:60%"></i><i style="height:72%"></i><i style="height:55%"></i><i style="height:90%"></i><i style="height:80%"></i><i style="height:95%"></i><i style="height:70%"></i><i style="height:88%"></i></div></div>
<div class="card"><span class="muted">Owner</span><div class="row"><span class="av">N</span><div><b>noam</b><div class="muted">Platform team</div></div></div><div class="row"><span class="muted">Region</span><b style="margin-left:auto">eu-west-1</b></div></div></div>
<div class="card"><div class="row"><b>Recent runs</b><span class="muted" style="margin-left:auto">4 this week</span></div><div class="row"><span class="pill ok">passed</span>#482<span class="muted" style="margin-left:auto">4m 12s</span></div><div class="row"><span class="pill bad">failed</span>#481<span class="muted" style="margin-left:auto">1m 03s</span></div><div class="row"><span class="pill ok">passed</span>#480<span class="muted" style="margin-left:auto">4m 30s</span></div></div></div></div>
<aside class="drawer"><h4>Webhooks</h4><div class="row"><span class="pill ok">200</span>/deploy</div><div class="row"><span class="pill bad">503</span>/audit</div><div class="row"><span class="pill ok">200</span>/billing</div></aside></body></html>`

interface DailyEntry { id: number; kind: string; speaker: string; agent: string | null; ticket: number | null; text: string; at: string; [k: string]: unknown }
interface DailyItem { title: string; body: string; why: string; [k: string]: unknown }

/** The fake agents answer the daily with one fixed sentence each; the shot shows what they say about their tickets. */
async function mockDaily(page: Page, d: Demo) {
  const REPORTS: Record<number, string> = {
    1: 'The search box filters as you type and writes `q` to the URL. Two component tests to go, then the PR.',
    2: 'Retries are in with backoff and jitter; the delivery log shows each attempt. Writing the test for the fifth failure.',
    3: '`/orbits` takes `limit` and `cursor` and returns `next_cursor`. The API tests pass; updating the UI list next.',
    6: 'Planned: one ISO 8601 format for every export, with a BOM for Excel. Starting on the CSV writer.',
    7: 'Plan ready: 5 attempts a minute per IP, then 429 with Retry-After. Waiting for the review of the plan.',
    8: 'Found it: the card border uses `--background` in the dark theme. The plan swaps it for `--border`.',
    [FAILING_ISSUE]: 'Blocked: `npm ci` fails on Node 22 because node-gyp 9.4 cannot build sqlite3. The manager proposed a separate ticket for the bump.',
    [DESIGN_ISSUE]: 'Two options for the orbit detail page are built: a dense table and cards with a drawer. Waiting for dana to pick one.',
  }
  await page.route(/\/api\/repos\/[^/]+\/dailies\/\d+$/, async (route) => {
    try {
      const res = await route.fetch()
      const v = (await res.json()) as { summary: string; entries: DailyEntry[]; item_list: DailyItem[]; recap: { new: { number: number }[]; counts: { new: number } } | null }
      // every demo ticket is a few days old, so all count as new: keep the newest few
      if (v.recap) {
        v.recap.new = v.recap.new.filter((t) => [DESIGN_ISSUE, 12, 11].includes(t.number))
        v.recap.counts.new = v.recap.new.length
      }
      const out: DailyEntry[] = []
      for (const e of v.entries) {
        if (e.kind === 'agent_report' && e.ticket != null && REPORTS[e.ticket]) e.text = REPORTS[e.ticket]
        if (e.kind === 'scrum_master' && /Good morning/.test(e.text)) e.text = `Good morning. Since the last daily: #${FAILING_ISSUE} failed at the Coder and ${v.recap?.counts.new ?? 3} tickets are new. Let us go through the work in progress.`
        if (e.kind === 'scrum_master' && /Ending the daily/.test(e.text)) {
          out.push({ ...e, id: e.id - 0.5, kind: 'user', speaker: 'maya', agent: null, ticket: null, text: 'Let us do the node-gyp bump first, I will take the new ticket.' })
          e.text = 'Thanks, maya. Then #10 waits for the bump and everything else goes on as planned. Ending the daily.'
        }
        out.push(e)
      }
      v.entries = out
      v.summary = 'Six tickets move as planned: the search box, webhook retries and pagination are close to a PR, and the export, sign-in and dark mode plans are ready. One blocker: #10 (Node 22) fails on node-gyp, and maya takes the dependency bump first. The orbit detail design waits for a pick between its two options.'
      v.item_list = v.item_list.slice(0, 3)
      const items = [
        { title: 'Bump node-gyp and sqlite3 before Node 22', body: 'node-gyp 9.4 does not build on Node 22. Move to node-gyp 10 and sqlite3 5.1.7, then retry #10.', why: 'The Coder of #10 is blocked on it.' },
        { title: 'Pick an option for the orbit detail page', body: 'Compare the dense table and the cards with a drawer in the studio.', why: `The design of #${DESIGN_ISSUE} waits for it.` },
        { title: 'Add a test for the fifth failed webhook delivery', body: 'After the last retry the delivery is marked failed; cover it.', why: 'The Coder of #2 named it as the last gap.' },
      ]
      v.item_list = items.map((it, i) => ({ ...(v.item_list[i] ?? v.item_list[0]), ...it, id: (v.item_list[i]?.id as string) ?? `demo-${i}` }))
      await route.fulfill({ response: res, json: v })
    } catch {
      /* the page closed while the request was in flight */
    }
  })
}

// ---- toggles and the safety net: drawn from mocked answers (the toggles API proxies to a live service, and a real net
// needs real coverage tools) ------------------------------------------------------------------------------------------

const ago = (days: number) => new Date(Date.now() - days * DAY).toISOString()

/** The Toggles page with one demo service: toggles in every state, one on long enough to want a cleanup ticket. */
async function mockToggles(page: Page, d: Demo) {
  const t = (name: string, description: string, state: string, ticket: number, pr: number | null, created: number, changed: number, by: string) =>
    ({ name, description, state, ticket, pr, created_at: ago(created), changed_at: ago(changed), changed_by: by })
  const service = {
    repo: d.slug, name: 'orbit', reachable: true, error: null,
    toggles: [
      t('orbit-57-bulk-export', 'Export the selected orbits as one CSV', 'on', 57, 63, 34, 21, 'maya'),
      t('orbit-44-dark-charts', 'Charts follow the dark theme', 'on', 44, 49, 12, 6, 'noam'),
      t('orbit-61-saved-filters', 'Save a filter set and share it as a link', 'testers', 61, 66, 5, 2, 'dana'),
      t('orbit-52-region-map', 'Orbits on a map, grouped by region', 'testers', 52, 58, 16, 9, 'sam'),
      t('orbit-68-webhook-replay', 'Replay a failed webhook delivery from its log', 'off', 68, 71, 1, 1, 'noam'),
      t('orbit-39-new-onboarding', 'The three-step onboarding for new teams', 'off', 39, 42, 40, 13, 'maya'),
    ],
    testers: [{ ip: '203.0.113.24', label: 'maya, office' }, { ip: '198.51.100.7', label: 'dana, home' }],
    machine_ip: '203.0.113.24', ticket_specs: [57, 44, 61, 52, 68, 39], orphan_specs: [], cleanup_after_days: 14,
  }
  await page.route('**/api/toggles', (route) => route.fulfill({ json: { services: [service] } }))
  // mifal's own toggles (real names and descriptions from this server), three of them, in different states
  const own: Record<string, [string, number, string]> = {
    'mifal-153-brain-evidence': ['on', 24, 'maya'], 'mifal-167-umbrellas': ['on', 5, 'noam'], 'mifal-260-brain-pack': ['off', 2, 'maya'],
  }
  await page.route('**/api/features', async (route) => {
    try {
      const res = await route.fetch()
      const view = (await res.json()) as { toggles: { name: string; state: string; changed_at: string; changed_by: string; created_at: string; cleanup: boolean }[]; new: string[] }
      view.toggles = view.toggles.filter((f) => own[f.name]).map((f) => {
        const [state, days, by] = own[f.name]
        return { ...f, state, changed_at: ago(days), created_at: ago(days + 3), changed_by: by, cleanup: state === 'on' && days >= 14 }
      })
      view.new = []
      await route.fulfill({ response: res, json: view })
    } catch {
      /* the page closed while the request was in flight */
    }
  })
}

const NET_ISSUE = 20
async function mockNet(page: Page, d: Demo) {
  const net = {
    issue: NET_ISSUE, state: 'approved', scope: 'area', paths: [], area: 'api', harness_issue: 21,
    survey: {
      summary: 'The orbit API: 38 routes, 4 CLI commands and 2 outside services.', languages: [{ language: 'typescript', reach_available: true, mutation_available: true, tool: 'istanbul' }],
      surfaces: [], counts: { http_route: 38, cli_command: 4, outside_call: 2 }, outside_services: [{ name: 'GitHub webhooks', strategy: 'record_replay_proxy' }],
      harness: { action: 'build', folder: 'api/test/net', note: '' }, targets: { surface: 100, reach: 90, mutation: 80 },
      plateau_rounds: 2, budget_usd: 40, allowed_differences: [], reason: '',
    },
  }
  const g = (surface: number, reach: number, mutation: number) => ({ surface, reach, mutation })
  const loop = {
    issue: NET_ISSUE, stop: { state: 'running', reason: 'Round 4: 3 tickets in flight' }, gauges: g(78, 71, 64),
    rounds: [
      { n: 1, scenarios_added: 0, gauges: g(41, 38, 30), delta: { surface: null, reach: null, mutation: null }, cost_usd: 3.1, at: ago(4) },
      { n: 2, scenarios_added: 14, gauges: g(63, 57, 51), delta: g(22, 19, 21), cost_usd: 7.4, at: ago(3) },
      { n: 3, scenarios_added: 9, gauges: g(78, 71, 64), delta: g(15, 14, 13), cost_usd: 6.2, at: ago(1) },
    ],
    children: [
      { issue: 21, kind: 'harness', targets: [], status: 'merged', pr: 22, cost_usd: 3.1, round: 1 },
      { issue: 23, kind: 'scenario', targets: ['orbits-list', 'orbits-create', 'orbits-update'], status: 'merged', pr: 24, cost_usd: 2.8, round: 2 },
      { issue: 25, kind: 'scenario', targets: ['webhooks-deliver', 'webhooks-retry'], status: 'merged', pr: 26, cost_usd: 2.3, round: 2 },
      { issue: 27, kind: 'scenario', targets: ['auth-sign-in', 'auth-rate-limit', 'auth-sign-out', 'auth-reset'], status: 'merged', pr: 28, cost_usd: 3.4, round: 3 },
      { issue: 29, kind: 'scenario', targets: ['export-csv', 'export-json'], status: 'in_progress', pr: 31, cost_usd: 1.2, round: 4 },
      { issue: 30, kind: 'gap', targets: ['orbits-delete'], status: 'in_progress', pr: null, cost_usd: 0.6, round: 4 },
      { issue: 32, kind: 'scenario', targets: ['cli-import', 'cli-prune', 'cli-report'], status: 'open', pr: null, cost_usd: 0, round: 4 },
    ],
    spent_usd: 19.3, paused_reason: null, bugs: [], dead_code: [], survivors: [], weak: ['orbits-delete'], uncovered: [], unavailable: {},
    round_open: true, check_step: null,
  }
  await page.route(`**/api/repos/${d.repo}/net/${NET_ISSUE}`, (route) => route.fulfill({ json: net }))
  await page.route(`**/api/repos/${d.repo}/net/${NET_ISSUE}/loop`, (route) => route.fulfill({ json: loop }))
}

/** Untriaged tickets with Haiku's board suggestions (fake mode stores none), and a few triaged lately. */
async function mockTriage(page: Page, d: Demo) {
  const hours = (h: number) => new Date(Date.now() - h * 3600 * 1000).toISOString()
  const ticket = (number: number, title: string, author: string, labels: string[], h: number, suggestion: unknown) =>
    ({ repo: d.repo, number, title, url: `https://github.com/${d.slug}/issues/${number}`, author, labels, arrived_at: hours(h), suggestion })
  const sug = (board: string, confidence: number, reason: string, runner_ups: { board: string; confidence: number }[]) => ({ board, confidence, reason, runner_ups, autonomy: null, autonomy_reason: '' })
  const items = [
    ticket(33, 'The orbit list takes 4 s to load with 500 orbits', 'noam', ['bug', 'performance'], 0.4, sug('default', 0.93, 'A performance bug in the list endpoint and its query: code work for the Development board.', [{ board: 'design', confidence: 0.12 }])),
    ticket(34, 'Redesign the empty state of the orbit list', 'dana', ['ui'], 1.5, sug('design', 0.86, 'Asks for a new screen state and its copy before any code: a design question.', [{ board: 'default', confidence: 0.31 }])),
    ticket(35, 'CSV export drops the region column', 'sam', ['bug'], 3, sug('default', 0.95, 'A clear bug with a known place to fix (the CSV writer).', [])),
    ticket(36, 'Group the notification settings by channel', 'maya', ['ui', 'settings'], 7, sug('design', 0.71, 'Reorganises a settings screen; the layout has to be decided first.', [{ board: 'default', confidence: 0.42 }])),
    ticket(37, 'Keep an audit log of owner changes', 'noam', ['enhancement', 'security'], 20, sug('default', 0.78, 'A new table, an API route and a small list in the UI: a build ticket.', [{ board: 'design', confidence: 0.24 }])),
    ticket(38, 'Should archived orbits count toward the plan limit?', 'dana', ['question'], 26, null),
  ]
  const recent = [
    { repo: d.repo, number: 31, title: 'Show the region on each orbit card', board: 'default', priority: 'normal', labels: ['ui'], triaged_at: hours(0.05), batch: null, undo_available: true, seconds_left: 420, undo_blocked: null, via: null },
    { repo: d.repo, number: 30, title: 'Pick icons for the orbit statuses', board: 'design', priority: 'low', labels: ['ui'], triaged_at: hours(2), batch: null, undo_available: false, seconds_left: 0, undo_blocked: 'A run started', via: null },
    { repo: d.repo, number: 29, title: 'Retry the nightly report when the mail server is down', board: 'default', priority: 'high', labels: ['bug'], triaged_at: hours(5), batch: null, undo_available: false, seconds_left: 0, undo_blocked: null, via: 'board' },
  ]
  const list = { untriaged_count: items.length, items, recent }
  await page.route(/\/api\/triage(\?.*)?$/, (route) => route.fulfill({ json: list }))
  await page.route(`**/api/repos/${d.repo}/triage`, (route) => route.fulfill({ json: list }))
}
