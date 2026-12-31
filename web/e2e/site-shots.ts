// Screenshots for the homepage (public/, docs/site.md). Run by scripts/site-screenshots.sh, never by the test suite:
//   node e2e/site-shots.ts <out-dir>
// Starts mifal in fake mode (fake GitHub and agents, no cost) on a throwaway home and a demo repo (acme/orbit),
// brings the tickets into a few states, and saves light and dark shots at 1440 px and 390 px.
// Everything on screen comes from the seed below: no real repo name, path, token or email.
import fs from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { execFileSync, spawn, type ChildProcess } from 'node:child_process'
import { chromium, type BrowserContext, type Page } from '@playwright/test'
import { FAKE_AGENT_RULES, moveTicket, seedBrain, setupExtras, shootExtras, type Demo } from './site-extras.ts'
import { shootProof } from './site-proof.ts'

const OUT = path.resolve(process.argv[2] ?? '../public/img')
const WEB_DIST = path.resolve(process.cwd(), 'dist')
const SERVER = path.resolve(process.cwd(), '../server')
// a short neutral path: the dashboard shows where the repo lives (never a user folder)
const ROOT = fs.mkdtempSync(path.join(fs.realpathSync('/tmp'), 'demo-'))
const HOME = path.join(ROOT, 'home')
const REPO_DIR = path.join(ROOT, 'orbit')
const ORIGIN = path.join(ROOT, 'origins', 'orbit.git')
const AGENT = path.join(ROOT, 'agent.yaml')
const REPO = 'orbit'
const GH = { owner: 'acme', name: 'orbit' }
const BOARD = `/r/${REPO}/w/default`
const BRAIN_DIR = path.join(ROOT, 'brain')

const ISSUES: [string, string, string[]][] = [
  ['Add a search box to the orbit list', 'Filter the list by name as you type and keep the filter in the URL.', ['enhancement', 'ui']],
  ['Retry failed webhook deliveries', 'Webhooks that return 5xx are dropped. Retry with backoff.', ['bug']],
  ['Paginate the /orbits endpoint', 'Add limit and cursor parameters and return next_cursor.', ['enhancement', 'api']],
  ['Fix the login redirect', 'After login the user lands on the start page instead of where they were.', ['bug']],
  ['Add the export button', 'Download the current list as CSV.', ['enhancement']],
  ['Pick a date format for exports', 'Exports show dates in three formats. Choose one.', ['enhancement']],
  ['Rate-limit the sign-in endpoint', '5 attempts per minute per IP, then 429 with Retry-After.', ['security']],
  ['Dark mode: card borders disappear', 'In the dark theme the card border has the background colour.', ['bug', 'ui']],
  ['Document how to run the tests', 'Add a short Development section to the README.', ['documentation']],
  ['Upgrade to Node 22', 'CI still runs Node 18, which is end of life.', ['chore']],
  ['Keyboard navigation for the grid', 'Arrow keys move focus between cards, Enter opens one.', ['accessibility', 'ui']],
  ['Show the build time in the footer', 'Display when the app was built.', ['ui']],
]
/** The demo's owner, who wrote every ticket but one: a card says so when somebody else wrote its ticket (docs/security.md). */
const OWNER = 'maya'
const OTHER_AUTHOR: Record<number, string> = { 12: 'sam' }

function git(cwd: string, ...args: string[]) {
  execFileSync('git', args, {
    cwd, stdio: 'ignore',
    env: { ...process.env, GIT_AUTHOR_NAME: 'demo', GIT_AUTHOR_EMAIL: 'demo@example.invalid', GIT_COMMITTER_NAME: 'demo', GIT_COMMITTER_EMAIL: 'demo@example.invalid' },
  })
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const s = net.createServer()
    s.once('error', reject)
    s.listen(0, '127.0.0.1', () => {
      const { port } = s.address() as net.AddressInfo
      s.close(() => resolve(port))
    })
  })
}

/** Poll until `fn` returns a truthy value or the deadline passes. */
async function until<T>(what: string, fn: () => Promise<T | false | null | undefined>, timeoutMs = 120_000): Promise<T> {
  const deadline = Date.now() + timeoutMs
  for (;;) {
    const v = await fn().catch(() => false)
    if (v) return v
    if (Date.now() > deadline) throw new Error(`timed out waiting for ${what}`)
    await new Promise((r) => setTimeout(r, 400))
  }
}

function seed() {
  fs.mkdirSync(REPO_DIR, { recursive: true })
  fs.mkdirSync(path.dirname(ORIGIN), { recursive: true })
  fs.mkdirSync(HOME, { recursive: true })
  fs.writeFileSync(path.join(REPO_DIR, 'README.md'), '# orbit\n\nA demo project for the mifal homepage.\n')
  fs.writeFileSync(path.join(REPO_DIR, 'package.json'), JSON.stringify({ name: 'orbit', version: '0.1.0', private: true, scripts: { test: 'node -e "process.exit(0)"' } }, null, 2) + '\n')
  fs.writeFileSync(path.join(REPO_DIR, '.gitignore'), 'node_modules/\n.mifal/runtime/\n.mifal/mifal.db*\n')
  git(REPO_DIR, 'init', '-b', 'main')
  git(REPO_DIR, 'add', '-A')
  git(REPO_DIR, 'commit', '-m', 'Initial commit')
  git(ROOT, 'init', '--bare', '-b', 'main', ORIGIN)
  git(REPO_DIR, 'remote', 'add', 'origin', ORIGIN)
  git(REPO_DIR, 'push', '-u', 'origin', 'main')

  const t = Date.now() - 4 * 24 * 3600 * 1000
  const slug = `${GH.owner}/${GH.name}`
  const issues = ISSUES.map(([title, body, labels], i) => {
    const ts = new Date(t + i * 5 * 3600 * 1000).toISOString()
    return {
      number: i + 1, title, body, state: 'open', url: `https://github.com/${slug}/issues/${i + 1}`,
      author: OTHER_AUTHOR[i + 1] ?? OWNER, labels, assignees: [], comments_count: 0, created_at: ts, updated_at: ts, comments: [],
    }
  })
  const state = {
    repo: { owner: GH.owner, name: GH.name, default_branch: 'main', viewer_login: OWNER, url: `https://github.com/${slug}` },
    issues, labels: {}, prs: [], reviews: {}, review_comments: {}, next_id: 1000, calls: [], blocked_by: {},
  }
  const fg = path.join(REPO_DIR, '.mifal', 'runtime', 'fake-github.json')
  fs.mkdirSync(path.dirname(fg), { recursive: true })
  fs.writeFileSync(fg, JSON.stringify(state, null, 2))

  // #1, #2, #3 stay in the Coder step, #7 and #8 in the Planner step; #6 waits; #4, #5 run to the end.
  fs.writeFileSync(
    AGENT,
    `defaults: {delay_s: 0.3, cost_usd: 0.04, turns: 6}
responses:
${FAKE_AGENT_RULES}  - match: {issue: 1, role: coder}
    delay_s: 3600
  - match: {issue: 2, role: coder}
    delay_s: 3600
  - match: {issue: 3, role: coder}
    delay_s: 3600
  - match: {issue: 7, role: planner}
    delay_s: 3600
  - match: {issue: 8, role: planner}
    delay_s: 3600
  - match: {role: coder}
    text: "Implemented the change."
    edits: [{path: "MIFAL_FAKE.md", append: "- {ticket} attempt {attempt}\\n"}]
`,
  )

  const env = { ...process.env, MIFAL_FAKE: '1', MIFAL_HOME: HOME }
  execFileSync('uv', ['run', 'mifal', 'repo', 'add', REPO_DIR, '--id', REPO, '--no-explore', '--home', HOME], { cwd: SERVER, stdio: 'inherit', env })
  // The origin is a local bare repo, which carries no GitHub slug: name it as an override (as the e2e setup does).
  fs.appendFileSync(path.join(REPO_DIR, '.mifal', 'config.yaml'), `runtime:\n  repo: ${slug}\n  max_concurrent: 5\n`)
  seedBrain({ server: SERVER, brainDir: BRAIN_DIR, slug, home: HOME })
}

async function startServer(port: number): Promise<ChildProcess> {
  const child = spawn('uv', ['run', 'mifal', 'ui', '--home', HOME, '--no-open', '--port', String(port)], {
    cwd: SERVER, stdio: 'ignore', detached: true,
    env: {
      ...process.env, MIFAL_WEB_DIST: WEB_DIST, MIFAL_FAKE: '1', MIFAL_OWNER_KEY: 'off', MIFAL_HOME: HOME, MIFAL_FAKE_AGENT: AGENT, MIFAL_POLL_INTERVAL_S: '1',
      MIFAL_CLAUDE_DIR: path.join(ROOT, 'claude'), MIFAL_BRAIN_DIR: BRAIN_DIR,
    },
  })
  child.unref()
  await until('the server', async () => (await fetch(`http://127.0.0.1:${port}/api/health`)).ok)
  return child
}

function stopServer(child: ChildProcess | undefined) {
  if (!child?.pid) return
  try { process.kill(-child.pid, 'SIGTERM') } catch { /* already gone */ }
}

interface Card { number: number; column: string; run?: { status?: string } | null; [k: string]: unknown }
interface Board { columns: { id: string; kind: string; name?: string }[]; cards: Card[]; [k: string]: unknown }

async function main() {
  fs.mkdirSync(OUT, { recursive: true })
  seed()
  const port = await freePort()
  const base = `http://127.0.0.1:${port}`
  const api = `${base}/api/repos/${REPO}`
  let server: ChildProcess | undefined
  try {
    server = await startServer(port)
    // the default cap is two runs at a time: raise it so five runs show as running at once
    const settings = (await (await fetch(`${base}/api/settings`)).json()) as Record<string, unknown>
    const put = await fetch(`${base}/api/settings`, { method: 'PUT', headers: { 'content-type': 'application/json', origin: base }, body: JSON.stringify({ ...settings, max_concurrent_total: 5 }) })
    if (!put.ok) throw new Error(`PUT /api/settings: ${put.status} ${await put.text()}`)
    const board = async (): Promise<Board> => (await fetch(`${api}/workflows/default/board`)).json() as Promise<Board>
    const summary = async () => {
      const b = await board()
      return JSON.stringify(b.cards.filter((c) => c.number <= 8).map((c) => ({ n: c.number, col: c.column, st: c.run?.status, err: (c.run as { error?: string } | null)?.error })))
    }
    const settled = async (ns: number[], running: boolean) => {
      const b = await board()
      const by = new Map(b.cards.map((c) => [c.number, c]))
      return ns.every((n) => {
        const c = by.get(n)
        const kind = b.columns.find((col) => col.id === c?.column)?.kind
        return running ? c?.run?.status === 'running' : !!c?.run && c.run.status !== 'running' && c.run.status !== 'queued' && kind !== 'ready'
      })
    }
    // the tickets nobody starts wait in the board's Backlog (a new issue is untriaged until a board claims it)
    for (const n of [9, 10, 11, 12]) {
      await until(`#${n} in the Backlog`, async () => {
        await moveTicket(base, REPO, n, { to: 'backlog', workflow: 'default' })
        return (await board()).cards.some((c) => c.number === n)
      }, 60_000)
    }
    // #4 and #5 run to the end; only then do the others start (the concurrency cap)
    for (const n of [4, 5]) await moveTicket(base, REPO, n, { to: 'ready', workflow: 'default' })
    await until('the first demo runs to finish', () => settled([4, 5], false), 120_000).catch(async (e) => { throw new Error(`${e.message}: ${await summary()}`) })
    for (const n of [1, 2, 3, 7, 8]) await moveTicket(base, REPO, n, { to: 'ready', workflow: 'default' })
    await until('the demo runs to start', () => settled([1, 2, 3, 7, 8], true), 120_000).catch(async (e) => { throw new Error(`${e.message}: ${await summary()}`) })
    await moveTicket(base, REPO, 6, { to: 'ready', workflow: 'default' }) // all five slots are taken: #6 waits, queued

    const browser = await chromium.launch()
    try {
      for (const scheme of ['light', 'dark'] as const) {
        const desktop = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: scheme, deviceScaleFactor: 1 })
        const mobile = await browser.newContext({ viewport: { width: 390, height: 844 }, colorScheme: scheme, deviceScaleFactor: 2, isMobile: true, hasTouch: true })
        try {
          await quiet(desktop)
          await quiet(mobile)
          await shootDesktop(await desktop.newPage(), base, scheme)
          await shootMobile(await mobile.newPage(), base, scheme)
        } finally {
          await desktop.close()
          await mobile.close()
        }
      }
    } finally {
      await browser.close()
    }
    // the social card: the light board in its own 1200x630 viewport
    const card = await chromium.launch()
    try {
      const ctx = await card.newContext({ viewport: { width: 1200, height: 1100 }, colorScheme: 'light', deviceScaleFactor: 1 })
      await quiet(ctx)
      const page = await ctx.newPage()
      await page.goto(base + BOARD)
      await page.getByTestId('card-1').waitFor({ state: 'visible', timeout: 30_000 })
      await settle(page)
      await zoomOut(page, 0.62)
      await settle(page)
      await save(page, 'og', '', { x: 0, y: 0, width: 1200, height: 630 })
      await ctx.close()
    } finally {
      await card.close()
    }

    // the second set (brain map, design studio, manager, daily): set up only now, since it adds tickets and runs
    const demo: Demo = { base, api, repo: REPO, repoDir: REPO_DIR, home: HOME, brainDir: BRAIN_DIR, server: SERVER, slug: `${GH.owner}/${GH.name}`, until }
    const { daily } = await setupExtras(demo)
    const extras = await chromium.launch()
    try {
      for (const scheme of ['light', 'dark'] as const) {
        const ctx = await extras.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: scheme, deviceScaleFactor: 1 })
        try {
          await quiet(ctx)
          const page = await ctx.newPage()
          await shootExtras(page, demo, scheme, daily, save, settle)
          await shootProof(page, demo, scheme, save, settle)
        } finally {
          await ctx.close()
        }
      }
    } finally {
      await extras.close()
    }
  } finally {
    stopServer(server)
    fs.rmSync(ROOT, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 }) // the server may still be writing its last files
  }
}

/** No update banner (it names this checkout's branch), no "verify this repo" hint and no "owner key is off" banner (only this demo
 *  server runs without it): none of them says anything about mifal. */
async function quiet(ctx: BrowserContext) {
  await ctx.addInitScript(`localStorage.setItem('mifal:verify-banner-dismissed:${REPO}', '1'); localStorage.setItem('mifal.design.tour', 'done')`)
  await ctx.route('**/api/update', (route) => route.fulfill({ json: { status: 'current' } }))
  await ctx.route('**/api/owner', (route) => route.fulfill({ json: { state: 'connected', via: 'browser', local_url: '' } }))
}

async function settle(page: Page) {
  await page.evaluate(() => document.fonts.ready)
  await page.waitForLoadState('networkidle').catch(() => {})
  await new Promise((r) => setTimeout(r, 400)) // let layout animations end
}

/** Shrink the page, but not its header: the header's menu measures itself to decide what fits, and a CSS zoom confuses it. */
async function zoomOut(page: Page, to: number) {
  await page.evaluate((z) => {
    document.documentElement.style.zoom = String(z)
    document.querySelector<HTMLElement>('header')!.style.zoom = String(1 / z)
  }, to)
  await settle(page)
}

/** The board's columns end well above the bottom once zoomed out: crop the empty page under them. */
async function boardCrop(page: Page) {
  const bottom = await page.locator('[data-testid^="column-"]').evaluateAll((els) => Math.max(...els.map((el) => el.getBoundingClientRect().bottom)))
  return { x: 0, y: 0, width: 1440, height: Math.min(900, Math.round(bottom) + 16) }
}

async function save(page: Page, name: string, scheme: string, clip?: { x: number; y: number; width: number; height: number }) {
  const text = await page.locator('body').innerText()
  for (const bad of [os.homedir(), os.userInfo().username, '/Users/', 'barakbl', 'mifal-e2e']) {
    if (bad && bad.length > 3 && text.includes(bad)) throw new Error(`${name}-${scheme}: the page shows "${bad}"; refusing to save`)
  }
  const file = scheme ? `${name}-${scheme}.png` : `${name}.png`
  await page.screenshot({ path: path.join(OUT, file), clip })
  console.log(`saved ${file}`)
}

async function shootDesktop(page: Page, base: string, scheme: string) {
  const go = async (p: string, ready: string) => {
    await page.goto(base + p)
    await page.locator(ready).first().waitFor({ state: 'visible', timeout: 30_000 })
    await settle(page)
  }
  // the board is wide: 70% shows every column
  const fit = () => zoomOut(page, 0.7)
  await go(BOARD, '[data-testid="card-1"]')
  await fit()
  await save(page, 'board', scheme, await boardCrop(page))

  await page.getByTestId('card-1').click()
  await page.waitForURL(/\/runs\//, { timeout: 15_000 }).catch(() => {})
  await settle(page)
  await save(page, 'run', scheme)

  await go(`/r/${REPO}/workflows/default`, '[data-testid="editor-canvas"]')
  await page.locator('[data-testid^="node-"]').first().waitFor({ state: 'visible', timeout: 30_000 })
  await new Promise((r) => setTimeout(r, 1500)) // the auto layout runs after the first paint
  await page.locator('.react-flow__controls-fitview').click()
  await settle(page)
  await save(page, 'editor', scheme)

  await go(BOARD, '[data-testid="card-1"]')
  await mockMergeLine(page)
  await page.reload()
  await page.getByTestId('merge-queue-strip').waitFor({ state: 'visible', timeout: 30_000 })
  await fit()
  await settle(page)
  await save(page, 'merge', scheme, await boardCrop(page))
  await page.unrouteAll({ behavior: 'ignoreErrors' })

  await go('/dashboard', 'main')
  await save(page, 'dashboard', scheme)
}

async function shootMobile(page: Page, base: string, scheme: string) {
  await page.goto(base + BOARD)
  await page.locator('[data-testid^="card-"]').first().waitFor({ state: 'visible', timeout: 30_000 })
  await settle(page)
  // the tab strip scrolls: bring the active tab (the one with the work) into view
  await page.locator('[role="tab"][aria-selected="true"]').first().scrollIntoViewIfNeeded().catch(() => {})
  await settle(page)
  await save(page, 'board-phone', scheme)
}

/** Three merged tickets in a line, drawn over the real board (a real merge needs a real GitHub). */
async function mockMergeLine(page: Page) {
  await page.route('**/api/repos/orbit/workflows/default/board', async (route) => {
    try {
      const res = await route.fetch()
      const b = (await res.json()) as Board
      const done = b.columns.find((c) => c.kind === 'done')?.id ?? 'done'
      const started = new Date(Date.now() - 4 * 60_000).toISOString()
      const base = b.cards.find((c) => c.number === 4) ?? b.cards[0] ?? ({} as Card)
      b.merge_enabled = true
      b.merge_turn_seconds = [540, 600, 660, 600]
      const merged = b.cards.filter((c) => ![4, 5, 9].includes(c.number))
      b.cards = [
        ...merged,
        { ...base, number: 4, title: ISSUES[3][0], column: done, labels: [], run: null, merge_state: 'merging', merge_step: 'ci', merge_step_started_at: started, merge_line_pos: 1, merge_detail: 'Waiting for CI: test · 4m' },
        { ...base, number: 5, title: ISSUES[4][0], column: done, labels: [], run: null, merge_state: 'train', merge_step: 'queued', merge_line_pos: 2, merge_line_after: 4, merge_detail: 'In line, #2, after #4' },
        { ...base, number: 9, title: ISSUES[8][0], column: done, labels: [], run: null, merge_state: 'train', merge_step: 'queued', merge_line_pos: 3, merge_line_after: 5, merge_detail: 'In line, #3, after #5' },
      ]
      await route.fulfill({ response: res, json: b })
    } catch {
      /* the page closed while a refetch was in flight */
    }
  })
}

main().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
