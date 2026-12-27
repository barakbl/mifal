// Safety net core screens (#689): the Build dialog (R1 to R3), the survey in its states (R4 to R7, R35, R45) and the
// `default` link to the coverage gauges on every screen (flow f1, R53). The net API is stubbed per state so every
// state is exact; the server side is covered by server/tests/test_net_routes.py.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Locator, type Page } from '@playwright/test'
import { rp, wp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const

const survey = (over: Record<string, unknown> = {}) => ({
  summary: '48 source files in python, typescript; 14 surfaces.',
  languages: [
    { language: 'python', reach_available: true, mutation_available: true, tool: 'coverage.py' },
    { language: 'typescript', reach_available: true, mutation_available: true, tool: 'istanbul' },
  ],
  surfaces: [], counts: { http_route: 6, cli_command: 3, web_page: 3, outside_call: 2 },
  outside_services: [{ name: 'api.github.com', strategy: 'repo_fake_mode' }, { name: 'api.stripe.com', strategy: 'record_replay_proxy' }],
  harness: { action: 'build', folder: 'e2e/net/harness', note: 'The first net also builds the harness; every later net reuses it.' },
  targets: { surface: 100, reach: 90, mutation: 80 }, plateau_rounds: 2, budget_usd: 12, allowed_differences: [], reason: '', ...over,
})
const net = (over: Record<string, unknown> = {}) => ({ issue: 700, state: 'ready', scope: 'repo', paths: [], area: '', harness_issue: null, survey: survey(), ...over })

async function stubNets(page: Page, list: unknown[], one?: unknown) {
  await page.route('**/api/repos/alpha/net', (route) => route.fulfill({ json: route.request().method() === 'GET' ? list : one }))
  await page.route(/\/api\/repos\/alpha\/net\/\d+$/, (route) => route.fulfill({ json: one }))
}

const none = { surface: null, reach: null, mutation: null }
const approved = (over: Record<string, unknown> = {}) => net({ state: 'approved', harness_issue: 701, ...over })
const child = (over: Record<string, unknown> = {}) => ({ issue: 702, kind: 'scenario', targets: ['http_route:/items'], status: 'open', pr: null, cost_usd: 0.6, passes_on_base: 0, approvals: 0, round: 1, ...over })
const ROUNDS = [
  { n: 1, scenarios_added: 6, gauges: { surface: 38, reach: 51, mutation: 44 }, delta: { surface: 38, reach: 51, mutation: 44 }, cost_usd: 2.4, at: '2026-12-01T10:00:00Z' },
  { n: 2, scenarios_added: 5, gauges: { surface: 71, reach: 74, mutation: 63 }, delta: { surface: 33, reach: 23, mutation: 19 }, cost_usd: 1.9, at: '2026-12-02T10:00:00Z' },
]
const loop = (over: Record<string, unknown> = {}) => ({
  issue: 700, stop: { state: 'running', reason: '' }, gauges: none, rounds: [], children: [], spent_usd: 0, paused_reason: null, bugs: [], dead_code: [],
  survivors: [], weak: [], uncovered: [], unavailable: {}, round_open: false, check_step: null, ...over,
})
const running = () => loop({
  gauges: ROUNDS[1].gauges, rounds: ROUNDS, spent_usd: 4.9, round_open: true,
  children: [child({ issue: 701, kind: 'harness', status: 'merged', pr: 40, cost_usd: 0.6, round: 0 }), child({ issue: 702, status: 'merged', pr: 41 }), child({ issue: 703, status: 'in_progress', targets: ['a', 'b', 'c'], cost_usd: 0.3, round: 3 }),
    child({ issue: 704, kind: 'gap', status: 'open', cost_usd: 0, round: 3 })],
})

async function stubLoop(page: Page, state: unknown, surface?: unknown) {
  await page.route(/\/api\/repos\/alpha\/net\/\d+\/loop$/, (route) => route.fulfill({ json: state }))
  if (surface) await page.route(/\/api\/repos\/alpha\/net\/\d+\/surface$/, (route) => route.fulfill({ json: surface }))
}

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

/** Screenshots of the page as it is now: 360 and desktop, light and dark. */
async function shoot(page: Page, requirement: string, screen: string, state: string, ready: () => Promise<void>, target?: Locator) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await ready()
      // sheets and theme changes animate: take the picture once the finite animations and transitions are done
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      if (target) await target.screenshot({ path: path.join(SHOTS, file) })
      else await page.screenshot({ path: path.join(SHOTS, file), fullPage: true })
      record({ requirement, screen, state, viewport: v.name, theme, file })
    }
  }
}

test.describe('safety net', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  // stubBoard's route.fetch() may still be in flight (the board polls) when a test ends
  test.afterEach(async ({ page }) => {
    await page.unrouteAll({ behavior: 'ignoreErrors' })
  })
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R1 Build safety net dialog: default (whole repo)', async ({ page }) => {
    await stubNets(page, [])
    await page.goto(rp('/net'))
    await page.getByTestId('net-build').click()
    await expect(page.getByTestId('scope-repo')).toHaveAttribute('aria-checked', 'true')
    await shoot(page, 'R1', 'build-dialog', 'default', async () => { await expect(page.getByTestId('net-dialog')).toBeVisible() })
  })

  test('R2 Build safety net dialog: paths chosen', async ({ page }) => {
    await stubNets(page, [])
    await page.goto(rp('/net'))
    await page.getByTestId('net-build').click()
    await page.getByTestId('scope-paths').click()
    await page.getByTestId('net-paths').fill('server/src/api\nweb/src/features/board')
    await shoot(page, 'R2', 'build-dialog', 'paths', async () => { await expect(page.getByTestId('net-start')).toBeEnabled() })
  })

  test('R3 Build safety net dialog: a net already running', async ({ page }) => {
    await stubNets(page, [net({ state: 'surveying', survey: null })])
    await page.goto(rp('/net'))
    await page.getByTestId('net-build').click()
    await expect(page.getByTestId('net-running')).toContainText('already running')
    await shoot(page, 'R3', 'build-dialog', 'running', async () => { await expect(page.getByTestId('net-running')).toBeVisible() })
  })

  test('R4 Survey approval: surveying', async ({ page }) => {
    await stubNets(page, [], net({ state: 'surveying', survey: null }))
    await page.goto(rp('/net/700'))
    await shoot(page, 'R4', 'survey', 'surveying', async () => { await expect(page.getByTestId('survey-surveying')).toBeVisible() })
  })

  test('R5 Survey approval: ready to approve (R30, R35, R45)', async ({ page }) => {
    await stubNets(page, [], net())
    await page.goto(rp('/net/700'))
    await expect(page.getByTestId('kind-http_route')).toContainText('6')
    await expect(page.getByTestId('target-reach')).toHaveValue('90')
    await shoot(page, 'R5', 'survey', 'ready', async () => { await expect(page.getByTestId('survey-approve')).toBeVisible() })
    for (const [r, s] of [['R30', 'survey-surfaces'], ['R35', 'survey-targets']] as const) {
      await shoot(page, r, 'survey', 'ready', async () => { await expect(page.getByTestId(s)).toBeVisible() })
    }
  })

  test('R6 Survey approval: language without a coverage adapter', async ({ page }) => {
    await stubNets(page, [], net({ survey: survey({ languages: [{ language: 'go', reach_available: false, mutation_available: false, tool: '' }] }) }))
    await page.goto(rp('/net/700'))
    await expect(page.getByTestId('lang-go')).toContainText('reach not available')
    await shoot(page, 'R6', 'survey', 'no-adapter', async () => { await expect(page.getByTestId('survey-unsupported')).toBeVisible() })
  })

  test('R7 Survey approval: survey failed', async ({ page }) => {
    await stubNets(page, [], net({ state: 'failed', survey: survey({ reason: 'No surfaces found in the scanned paths.' }) }))
    await page.goto(rp('/net/700'))
    await expect(page.getByTestId('survey-failed')).toContainText('No surfaces found')
    await shoot(page, 'R7', 'survey', 'failed', async () => { await expect(page.getByTestId('survey-retry')).toBeVisible() })
  })

  for (const [from, url, ready] of [
    ['the Build dialog screen', '/net', 'net-build'],
    ['the survey', '/net/700', 'survey-ready'],
  ] as const) {
    test(`Any screen · default → coverage-gauges-page (from ${from})`, async ({ page }) => {
      await stubNets(page, [], net())
      await page.goto(rp(url))
      await expect(page.getByTestId(ready)).toBeVisible()
      await page.getByTestId('net-nav').locator('a[data-action="nav"]').click()
      await expect(page).toHaveURL(/\/r\/alpha\/net\/gauges$/)
      await expect(page.locator('[data-screen="coverage-gauges-page"]')).toBeVisible()
    })
  }

  // ---- the program page: following an approved net (#691) -------------------------------------------------------------
  test('R8 Net page: building the harness', async ({ page }) => {
    await stubNets(page, [approved()], approved())
    await stubLoop(page, loop({ stop: { state: 'building_harness', reason: 'Waiting for the harness ticket #701.' }, children: [child({ issue: 701, kind: 'harness', round: 0 })] }))
    await page.goto(rp('/net/700'))
    await expect(page.getByTestId('net-state-building_harness')).toContainText('harness ticket #701')
    await expect(page.getByTestId('net-nav').locator('a[data-action="nav"]')).toBeVisible()
    await shoot(page, 'R8', 'net-page', 'building-harness', async () => { await expect(page.getByTestId('net-children')).toBeVisible() })
  })

  test('R9 Net page: round running (R29, R31, R32)', async ({ page }) => {
    await stubNets(page, [approved()], approved())
    await stubLoop(page, running())
    await page.goto(rp('/net/700'))
    await expect(page.getByTestId('net-state-running')).toContainText('in flight')
    await expect(page.getByTestId('gauge-surface-value')).toHaveText('71%')
    await expect(page.getByTestId('round-2')).toBeVisible()
    await expect(page.getByTestId('child-701')).toBeVisible()
    await expect(page.getByTestId('net-report')).toHaveCount(0)
    await shoot(page, 'R9', 'net-page', 'running', async () => { await expect(page.getByTestId('net-gauges')).toBeVisible() })
  })

  for (const [reason, text] of [['queued', 'waiting for a run slot'], ['usage_limit', 'usage limit']] as const) {
    test(`R10 Net page: paused (${reason})`, async ({ page }) => {
      await stubNets(page, [approved()], approved())
      await stubLoop(page, { ...running(), stop: { state: 'paused', reason: '' }, paused_reason: reason })
      await page.goto(rp('/net/700'))
      await expect(page.getByTestId('net-state-paused')).toContainText(text)
      await shoot(page, 'R10', 'net-page', `paused-${reason}`, async () => { await expect(page.getByTestId('net-state-paused')).toBeVisible() })
    })
  }

  const DONE = {
    gauges: { surface: 100, reach: 93, mutation: 84 }, rounds: [...ROUNDS, { n: 3, scenarios_added: 4, gauges: { surface: 100, reach: 93, mutation: 84 }, delta: { surface: 29, reach: 19, mutation: 21 }, cost_usd: 1.6, at: '2026-12-03T10:00:00Z' }],
    spent_usd: 6.5, children: [child({ issue: 701, kind: 'harness', status: 'merged', pr: 40, round: 0 }), child({ issue: 702, status: 'merged', pr: 41 })],
  }
  test('R11 Net page: targets met, add the check (R29, R31, R32)', async ({ page }) => {
    await stubNets(page, [approved()], approved())
    let calls = 0
    await stubLoop(page, loop({ ...DONE, stop: { state: 'targets_met', reason: '' } }))
    await page.route(/\/api\/repos\/alpha\/net\/\d+\/loop\/add-check$/, (route) => { calls += 1; return route.fulfill({ json: loop({ ...DONE, stop: { state: 'targets_met', reason: '' }, check_step: ['Dev: v2 (active) checks the safety net'] }) }) })
    await page.goto(rp('/net/700'))
    await expect(page.getByTestId('net-state-targets_met')).toBeVisible()
    await expect(page.getByTestId('gauge-reach-value')).toHaveText('93%')
    await shoot(page, 'R11', 'net-page', 'targets-met', async () => { await expect(page.getByTestId('net-report')).toBeVisible() })
    await page.getByTestId('net-add-check').click()
    await expect(page.getByTestId('net-check-ticket')).toContainText('Safety net check added')
    expect(calls).toBe(1)
  })

  test('R12 Net page: stopped on a plateau', async ({ page }) => {
    await stubNets(page, [approved()], approved())
    await stubLoop(page, loop({ ...DONE, gauges: { surface: 88, reach: 80, mutation: 61 }, stop: { state: 'plateau', reason: 'Gain under 1% for 2 rounds.' }, uncovered: ['http_route:/export (missing)', 'cli_command:prune (weak)'] }))
    await page.goto(rp('/net/700'))
    await expect(page.getByTestId('net-state-plateau')).toContainText('plateau')
    await expect(page.getByTestId('net-uncovered')).toContainText('cli_command:prune (weak)')
    await shoot(page, 'R12', 'net-page', 'plateau', async () => { await expect(page.getByTestId('net-report')).toBeVisible() })
  })

  test('R13 Net page: stopped on the budget (a gauge not available)', async ({ page }) => {
    await stubNets(page, [approved()], approved())
    await stubLoop(page, loop({ ...DONE, gauges: { surface: 64, reach: null, mutation: null }, spent_usd: 12.4, stop: { state: 'budget', reason: '' },
      unavailable: { reach: 'the reach tool could not run', mutation: 'mutation needs the reach report' }, uncovered: ['http_route:/export (missing)'] }))
    await page.goto(rp('/net/700'))
    await expect(page.getByTestId('net-state-budget')).toContainText('budget')
    await expect(page.getByTestId('gauge-reach-why')).toContainText('Not available')
    await shoot(page, 'R13', 'net-page', 'budget', async () => { await expect(page.getByTestId('net-report')).toBeVisible() })
  })

  // ---- the surface map (R14 to R16) -----------------------------------------------------------------------------------
  const AREAS = ['server/api', 'server/engine', 'web/board', 'web/net', 'cli']
  const MANY = Array.from({ length: 320 }, (_, i) => ({
    id: `http_route:/r${i}`, kind: i % 4 === 0 ? 'cli_command' : 'http_route', name: `/r${i}`, area: AREAS[i % AREAS.length],
    status: i % 7 === 0 ? 'weak' : i % 3 === 0 ? 'missing' : 'covered', scenarios: [], reach: [], survivors: [],
  }))
  const WEAK = {
    ...MANY[7], id: 'http_route:/items', name: '/items', status: 'weak', scenarios: ['e2e/net/items.spec.ts'], reach: ['server/api/items.py'],
    survivors: [{ file: 'server/api/items.py', line: 42, kind: 'flip_condition', before: 'if page > 0:', after: 'if page < 0:', reached_by: ['http_route:/items'], killed: false },
      { file: 'server/api/items.py', line: 57, kind: 'change_constant', before: 'limit = 50', after: 'limit = 51', reached_by: ['http_route:/items'], killed: false }],
  }

  test('R14 Surface map: many items', async ({ page }) => {
    await stubNets(page, [approved()], approved())
    await stubLoop(page, running(), { items: MANY })
    await page.goto(rp('/net/700/surface'))
    await expect(page.getByTestId('surface-legend')).toContainText('320 items')
    await expect(page.locator('[data-testid^="surface-cell-"]')).toHaveCount(320)
    await page.getByTestId('filter-status-weak').click()
    await expect(page.locator('[data-testid^="surface-cell-"][data-status="covered"]')).toHaveCount(0)
    await page.getByTestId('filter-status-all').click()
    await expect(page.getByTestId('net-nav').locator('a[data-action="nav"]')).toBeVisible()
    await shoot(page, 'R14', 'surface-map', 'many-items', async () => { await expect(page.getByTestId('surface-map')).toBeVisible() })
  })

  test('R15 Surface map: item detail', async ({ page }) => {
    await stubNets(page, [approved()], approved())
    await stubLoop(page, running(), { items: [...MANY.slice(0, 40), { ...MANY[1], id: 'http_route:/orders', name: '/orders', status: 'covered', scenarios: ['e2e/net/orders.spec.ts', 'e2e/net/orders-edge.spec.ts'], reach: ['server/api/orders.py'] }] })
    await page.goto(rp('/net/700/surface'))
    await page.getByTestId('surface-cell-http_route:/orders').click()
    await expect(page.getByTestId('surface-scenarios')).toContainText('orders-edge.spec.ts')
    await shoot(page, 'R15', 'surface-map', 'item-detail', async () => { await expect(page.getByTestId('surface-detail')).toBeVisible() })
  })

  test('R16 Surface map: weak item (mutants survived)', async ({ page }) => {
    await stubNets(page, [approved()], approved())
    await stubLoop(page, running(), { items: [...MANY.slice(0, 40), WEAK] })
    await page.goto(rp('/net/700/surface'))
    await page.getByTestId('surface-cell-http_route:/items').click()
    await expect(page.getByTestId('surface-weak-note')).toBeVisible()
    await expect(page.getByTestId('surface-survivor')).toHaveCount(2)
    await shoot(page, 'R16', 'surface-map', 'weak-item', async () => { await expect(page.getByTestId('surface-detail')).toBeVisible() })
  })

  // ---- the umbrella card on the board (R20 to R22) --------------------------------------------------------------------
  const CARD = {
    number: 700, title: 'Safety net: the whole repo', url: 'https://github.com/example/alpha/issues/700', state: 'open', labels: [], author: 'octo', assignees: [],
    created_at: '2026-12-01T09:00:00Z', updated_at: '2026-12-02T09:00:00Z', column: 'backlog', queue_pos: null, run: null, feedback_pending: false,
    workflow_id: null, needs_workflow: false, umbrella: true, sub_done: 2, sub_total: 4,
  }
  async function stubBoard(page: Page, state: unknown) {
    await page.route(/\/api\/repos\/alpha\/workflows\/default\/board$/, async (route) => {
      const res = await route.fetch()
      const board = (await res.json()) as { cards: unknown[] }
      await route.fulfill({ response: res, json: { ...board, cards: [CARD, ...board.cards.filter((c) => (c as { number: number }).number !== 700)] } })
    })
    await stubNets(page, [approved()], approved())
    await stubLoop(page, state)
  }
  async function shootCard(page: Page, requirement: string, state: string) {
    await page.goto(wp())
    const card = page.getByTestId('card-700') // the whole umbrella card; the board itself scrolls inside the page
    await expect(page.getByTestId('net-card-700')).toBeVisible()
    await shoot(page, requirement, 'board-card', state, async () => {
      await expect(page.getByTestId('net-card-700')).toBeVisible()
      await page.evaluate(() => { // show the whole card: free it from its scroller and move the phone's fixed bars out of the way
        for (let el = document.querySelector<HTMLElement>('[data-testid="card-700"]')?.parentElement; el && el !== document.body; el = el.parentElement) {
          el.style.overflow = 'visible'; el.style.maxHeight = 'none'
        }
        document.querySelectorAll<HTMLElement>('body *').forEach((el) => { if (getComputedStyle(el).position === 'fixed' && el.getBoundingClientRect().bottom >= window.innerHeight - 1) el.style.visibility = 'hidden' })
        document.querySelector('[data-testid="card-700"]')?.scrollIntoView({ block: 'center' })
      })
    }, card)
  }

  test('R20 Net card on the board: running', async ({ page }) => {
    await stubBoard(page, running())
    await shootCard(page, 'R20', 'running')
    await expect(page.getByTestId('net-card-state-700')).toContainText('Running')
  })

  test('R21 Net card on the board: paused', async ({ page }) => {
    await stubBoard(page, { ...running(), stop: { state: 'paused', reason: '' }, paused_reason: 'queued' })
    await shootCard(page, 'R21', 'paused')
    await expect(page.getByTestId('net-card-state-700')).toContainText('Paused')
  })

  test('R22 Net card on the board: done', async ({ page }) => {
    await stubBoard(page, loop({ ...DONE, stop: { state: 'targets_met', reason: '' } }))
    await shootCard(page, 'R22', 'done')
    await expect(page.getByTestId('net-card-state-700')).toContainText('Done')
  })

  const bugs = [
    { id: 'b1', scenario: 'Create an issue with an empty title', observed: 'The API answers 200 and stores a ticket without a title.', why: 'The docs say a title is required; a 422 was expected.', ticket: null },
    { id: 'b2', scenario: 'Close a ticket twice', observed: 'The second close answers 500 with a stack trace.', why: 'Closing is meant to be idempotent.', ticket: 812 },
  ]
  const deadCode = [
    { id: 'd1', file: 'server/src/mifal/legacy/very/long/path/to/the/old_importer.py', lines: [12, 13, 14], reason: 'No route, command or test reaches this function.', status: 'waiting' },
    { id: 'd2', file: 'web/src/features/old/OldPanel.tsx', lines: [1, 2], reason: 'Not imported anywhere.', status: 'confirmed' },
  ]
  async function stubFindings(page: Page, state: unknown, after?: unknown) {
    await stubLoop(page, state)
    await page.route(/\/api\/repos\/alpha\/net\/700\/loop\/dead-code\/[^/]+\/(confirm|reject)$/, (route) => route.fulfill({ json: after }))
  }

  test('R17 Suspected bugs and dead code: nothing to review', async ({ page }) => {
    await stubFindings(page, loop())
    await page.goto(rp('/net/700/findings'))
    await expect(page.getByTestId('findings-empty')).toContainText('Nothing to review')
    await shoot(page, 'R17', 'findings', 'empty', async () => { await expect(page.getByTestId('findings-empty')).toBeVisible() })
  })

  test('R18 Suspected bugs and dead code: suspected bugs listed (R33, R46)', async ({ page }) => {
    await stubFindings(page, loop({ bugs }))
    await page.goto(rp('/net/700/findings'))
    await expect(page.getByTestId('bug-ticket-b1')).toBeVisible()
    await expect(page.getByTestId('bug-ticket-link-b2')).toContainText('#812')
    for (const r of ['R18', 'R33', 'R46']) {
      await shoot(page, r, 'findings', 'bugs', async () => { await expect(page.getByTestId('findings-bugs')).toBeVisible() })
    }
  })

  test('R19 Suspected bugs and dead code: dead code waiting for confirmation (R34, R47)', async ({ page }) => {
    await stubFindings(page, loop({ dead_code: deadCode }), loop({ dead_code: [{ ...deadCode[0], status: 'rejected' }, deadCode[1]] }))
    await page.goto(rp('/net/700/findings'))
    await expect(page.getByTestId('dead-confirm-d1')).toBeVisible()
    for (const r of ['R19', 'R34', 'R47']) {
      await shoot(page, r, 'findings', 'dead-code', async () => { await expect(page.getByTestId('findings-dead')).toBeVisible() })
    }
    await page.setViewportSize({ width: 1280, height: 860 })
    await page.getByTestId('dead-reject-d1').click()
    await page.getByTestId('dead-decision-ok').click() // a decision that cannot be undone asks first
    await expect(page.getByTestId('dead-status-d1')).toContainText('Reopened as a gap')
  })

  // The check step is the next ticket (#693).
  for (const r of ['R36']) {
    test.fixme(`Stub: ${r} (built by #693)`, () => {})
  }
})
