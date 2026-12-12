// Safety net core screens (#689): the Build dialog (R1 to R3), the survey in its states (R4 to R7, R35, R45) and the
// `default` link to the coverage gauges on every screen (flow f1, R53). The net API is stubbed per state so every
// state is exact; the server side is covered by server/tests/test_net_routes.py.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { rp } from './helpers'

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

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

/** Screenshots of the page as it is now: 360 and desktop, light and dark. */
async function shoot(page: Page, requirement: string, screen: string, state: string, ready: () => Promise<void>) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await ready()
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file), fullPage: true })
      record({ requirement, screen, state, viewport: v.name, theme, file })
    }
  }
}

test.describe('safety net', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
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
      await page.locator('a[data-action="nav"]').click()
      await expect(page).toHaveURL(/\/r\/alpha\/net\/gauges$/)
      await expect(page.locator('[data-screen="coverage-gauges-page"]')).toBeVisible()
    })
  }

  const loop = (over: Record<string, unknown> = {}) => ({
    issue: 700, stop: { state: 'running', reason: '' }, gauges: { surface: null, reach: null, mutation: null }, spent_usd: 0,
    bugs: [], dead_code: [], uncovered: [], unavailable: {}, round_open: false, ...over,
  })
  const bugs = [
    { id: 'b1', scenario: 'Create an issue with an empty title', observed: 'The API answers 200 and stores a ticket without a title.', why: 'The docs say a title is required; a 422 was expected.', ticket: null },
    { id: 'b2', scenario: 'Close a ticket twice', observed: 'The second close answers 500 with a stack trace.', why: 'Closing is meant to be idempotent.', ticket: 812 },
  ]
  const deadCode = [
    { id: 'd1', file: 'server/src/mifal/legacy/very/long/path/to/the/old_importer.py', lines: [12, 13, 14], reason: 'No route, command or test reaches this function.', status: 'waiting' },
    { id: 'd2', file: 'web/src/features/old/OldPanel.tsx', lines: [1, 2], reason: 'Not imported anywhere.', status: 'confirmed' },
  ]
  async function stubLoop(page: Page, state: unknown, after?: unknown) {
    await page.route('**/api/repos/alpha/net/700/loop', (route) => route.fulfill({ json: state }))
    await page.route(/\/api\/repos\/alpha\/net\/700\/loop\/dead-code\/[^/]+\/(confirm|reject)$/, (route) => route.fulfill({ json: after }))
  }

  test('R17 Suspected bugs and dead code: nothing to review', async ({ page }) => {
    await stubLoop(page, loop())
    await page.goto(rp('/net/700/findings'))
    await expect(page.getByTestId('findings-empty')).toContainText('Nothing to review')
    await shoot(page, 'R17', 'findings', 'empty', async () => { await expect(page.getByTestId('findings-empty')).toBeVisible() })
  })

  test('R18 Suspected bugs and dead code: suspected bugs listed (R33, R46)', async ({ page }) => {
    await stubLoop(page, loop({ bugs }))
    await page.goto(rp('/net/700/findings'))
    await expect(page.getByTestId('bug-ticket-b1')).toBeVisible()
    await expect(page.getByTestId('bug-ticket-link-b2')).toContainText('#812')
    for (const r of ['R18', 'R33', 'R46']) {
      await shoot(page, r, 'findings', 'bugs', async () => { await expect(page.getByTestId('findings-bugs')).toBeVisible() })
    }
  })

  test('R19 Suspected bugs and dead code: dead code waiting for confirmation (R34, R47)', async ({ page }) => {
    await stubLoop(page, loop({ dead_code: deadCode }), loop({ dead_code: [{ ...deadCode[0], status: 'rejected' }, deadCode[1]] }))
    await page.goto(rp('/net/700/findings'))
    await expect(page.getByTestId('dead-confirm-d1')).toBeVisible()
    for (const r of ['R19', 'R34', 'R47']) {
      await shoot(page, r, 'findings', 'dead-code', async () => { await expect(page.getByTestId('findings-dead')).toBeVisible() })
    }
    await page.setViewportSize({ width: 1280, height: 860 })
    await page.getByTestId('dead-reject-d1').click()
    await expect(page.getByTestId('dead-status-d1')).toContainText('Reopened as a gap')
  })

  // The gauges, rounds, child tickets, suspected bugs, dead code and the check step are the next tickets (#691 to #693).
  for (const r of ['R29', 'R31', 'R32', 'R36']) {
    test.fixme(`Stub: ${r} (built by #691 to #693)`, () => {})
  }
})
