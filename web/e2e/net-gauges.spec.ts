// #1480: the gauges page (`/r/alpha/net/gauges`) in all its states (no net, building, first round, running, waiting, done,
// cannot measure) on a phone (360), an unfolded iPhone (951x669) and a desktop, light and dark. The net API is stubbed per state;
// the server side is covered by server/tests/test_net_driver.py and test_net_routes.py. The phone audit visits the page too
// (phone-routes.json).
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SIZES = [
  { name: '360', width: 360, height: 780 },
  { name: 'unfolded iPhone', width: 951, height: 669 },
  { name: 'desktop', width: 1440, height: 900 },
] as const
const THEMES = ['dark', 'light'] as const // dark first

const survey = {
  summary: '', languages: [{ language: 'python', reach_available: true, mutation_available: true, tool: 'coverage.py' }], surfaces: [], counts: {},
  outside_services: [], harness: null, targets: { surface: 100, reach: 90, mutation: 80 }, plateau_rounds: 2, budget_usd: 12, allowed_differences: [], reason: '',
}
const net = (over: Record<string, unknown> = {}) => ({ issue: 700, state: 'approved', scope: 'repo', paths: [], area: '', harness_issue: 701, survey, check_folders: ['server'], ...over })
const none = { surface: null, reach: null, mutation: null }
const loop = (over: Record<string, unknown> = {}) => ({
  issue: 700, stop: { state: 'running', reason: '' }, gauges: none, rounds: [], children: [], spent_usd: 0, paused_reason: null, bugs: [], dead_code: [],
  survivors: [], weak: [], uncovered: [], unavailable: {}, round_open: false, check_step: null, user_paused: false, next_step: '', measuring: false,
  missing: [], programs: [], measured_on: '', result_sent: false, ...over,
})
const ROUNDS = [
  { n: 1, scenarios_added: 6, gauges: { surface: 38, reach: 51, mutation: 44 }, delta: { surface: 38, reach: 51, mutation: 44 }, cost_usd: 2.4, at: '2026-12-01T10:00:00Z' },
  { n: 2, scenarios_added: 5, gauges: { surface: 71, reach: 74, mutation: 63 }, delta: { surface: 33, reach: 23, mutation: 19 }, cost_usd: 1.9, at: '2026-12-02T10:00:00Z' },
  { n: 3, scenarios_added: 4, gauges: { surface: 100, reach: 93, mutation: 84 }, delta: { surface: 29, reach: 19, mutation: 21 }, cost_usd: 1.6, at: '2026-12-03T10:00:00Z' },
]
const midway = { gauges: ROUNDS[1].gauges, rounds: ROUNDS.slice(0, 2) }
const programs = [{ name: 'python', passed: 41, failed: 0, reason: '' }, { name: 'go', passed: 30, failed: 11, reason: 'scenario items.spec.ts failed: expected 200, got 404' }]

const STATES: { name: string; nets: unknown[]; loop?: unknown; expect: string }[] = [
  { name: 'no-net', nets: [], expect: 'gauges-none' },
  { name: 'building', nets: [net()], expect: 'gauges', loop: loop({ stop: { state: 'building_harness', reason: 'Waiting for the harness ticket #701.' }, next_step: 'The first round starts when the harness is merged.' }) },
  { name: 'first-round', nets: [net()], expect: 'gauges', loop: loop({ measuring: true, next_step: 'Measuring the gauges now.' }) },
  { name: 'running', nets: [net()], expect: 'gauges', loop: loop({
    ...midway, next_step: '2 tickets are being worked on. The next round starts when they are merged or closed.', programs, measured_on: 'python',
    missing: ['7 of 24 things it does still have no test that proves them', 'Code the tests run is 74%, the target is 90%'],
    bugs: [{ id: 'b1', scenario: 'items', observed: 'The total is wrong when two items share a name', why: '', ticket: null }],
  }) },
  { name: 'waiting', nets: [net()], expect: 'gauges', loop: loop({ ...midway, stop: { state: 'paused', reason: 'The Claude usage limit is in effect.' }, paused_reason: 'usage_limit', next_step: 'The net goes on by itself when the Claude limit is over.' }) },
  { name: 'done', nets: [net({ state: 'closed' })], expect: 'gauges', loop: loop({ gauges: ROUNDS[2].gauges, rounds: ROUNDS, stop: { state: 'targets_met', reason: '' }, next_step: 'Nothing more is needed.' }) },
  { name: 'closed-mid-run', nets: [net({ state: 'closed' })], expect: 'gauges', loop: loop({ ...midway, measuring: true, next_step: 'Measuring the gauges now.' }) },
  { name: 'cannot-measure', nets: [net()], expect: 'gauges', loop: loop({
    stop: { state: 'cannot_measure', reason: 'No gauge could be measured.' }, next_step: 'Fix the cause shown on each gauge, then press Go on.',
    unavailable: {
      surface: 'no route, command or page was found in server. Next: check the folders under Check new routes in.',
      reach: 'the reach tool could not run: the reach command failed (exit 2). Next: fix `reach.python` in e2e/net/harness/harness.json; it is tried again in the next round.',
      mutation: 'the test command failed on the untouched code (exit 1). Next: make `npx playwright test` pass on the base branch; it is tried again in the next round.',
    },
  }) },
]

const stateLoop = (name: string) => STATES.find((s) => s.name === name)?.loop

async function stub(page: Page, nets: unknown[], state?: unknown) {
  await page.route('**/api/repos/alpha/net', (route) => route.fulfill({ json: nets }))
  if (state) await page.route(/\/api\/repos\/alpha\/net\/\d+\/loop$/, (route) => route.fulfill({ json: state }))
}

test.describe('the gauges page', () => {
  test.skip(({ isMobile }) => isMobile, 'it resizes to the three sizes itself')
  test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: 'ignoreErrors' }) })

  for (const s of STATES) {
    test(`${s.name}: fits every size, light and dark`, async ({ page }) => {
      await stub(page, s.nets, s.loop)
      await page.goto(rp('/net/gauges'))
      await expect(page.getByTestId(s.expect)).toBeVisible()
      for (const size of SIZES) {
        for (const theme of THEMES) {
          await page.setViewportSize({ width: size.width, height: size.height })
          await page.emulateMedia({ colorScheme: theme })
          await page.evaluate((t) => document.documentElement.classList.toggle('dark', t === 'dark'), theme)
          await expect.poll(() => noHorizontalScroll(page), { message: `${size.name} ${theme}: the page scrolls sideways` }).toBe(true)
          await expect(page.getByRole('heading', { name: 'Safety net', level: 1 })).toBeVisible()
        }
      }
    })
  }

  test('the gauges and their history have words and numbers for a screen reader', async ({ page }) => {
    await stub(page, [net()], stateLoop('running'))
    await page.goto(rp('/net/gauges'))
    await expect(page.getByRole('img', { name: 'Things it does: 71%, target 100%, +33 points since the last round' })).toBeVisible()
    await expect(page.getByRole('img', { name: 'Things it does over 2 rounds: round 1: 38%, round 2: 71%' })).toBeVisible()
    await expect(page.getByTestId('gauges-status')).toContainText('Working on the missing tests')
    await expect(page.getByTestId('program-go')).toContainText('30 pass, 11 fail.')
  })

  test('a gauge that cannot be measured says why on a phone', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 780 })
    await stub(page, [net()], stateLoop('cannot-measure'))
    await page.goto(rp('/net/gauges'))
    await expect(page.getByTestId('gauge-mutation-why')).toContainText('the test command failed on the untouched code')
    await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
    await expect.poll(() => noHorizontalScroll(page)).toBe(true)
  })
})
