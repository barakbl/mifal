// The Challenger's view panel on the run page and the bug-cause guess on Triage (#1200): R25 to R30, R48 to R51, R60,
// and the four flows (R83 to R86). The scorecard, budget, challenges and regression APIs are stubbed per state so each
// state is exact; the server side is covered by server/tests (scorecard, regression).
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page, type Route } from '@playwright/test'
import { makeScorecard, makeScorecardOut, REWORK, FAILED } from '../src/features/runs/fixtures.challenger'
import { buildRun, buildSteps } from '../src/features/runs/fixtures'
import { makeTicket, makeTriage } from '../src/features/triage/fixtures'
import { YOUR_CALL_CARD } from '../src/features/challenger/fixtures'
import type { Regression, Scorecard, SeenBefore } from '../src/lib/api/types'
import { rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const TICKET = '1200'
const json = (body: unknown, status = 200) => (route: Route) => route.fulfill({ status, json: body })

const FEATURES = { new: [], toggles: [{ name: 'mifal-1204-challenger', description: 'The Challenger', state: 'on', ticket: 1204, pr: null, created_at: '2026-12-01T10:00:00+00:00', changed_at: '2026-12-01T10:00:00+00:00', changed_by: 'ui', declared: true, cleanup: false }] }
const BUDGET = { week: '2026-W52', week_starts_at: '2026-12-21T00:00:00+00:00', resets_at: '2026-12-28T00:00:00+00:00', cap_usd: 20, spent_usd: 20, reserved_usd: 0, remaining_usd: 0, by_kind: {}, by_challenge: [], by_billing: {}, blocked: { reason: 'budget_cap', message: 'error: cap reached. next: raise it' }, weeks: [], ledger: [] }

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

/** 360 and desktop, light and dark: no sideways scroll at any size. */
async function shoot(page: Page, requirement: string | string[], screen: string, state: string, ready: () => Promise<void>) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await ready()
      await page.evaluate(() => window.scrollTo(0, 0)) // a full-page shot taken while scrolled shows the sticky app bar in the middle of the page
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true)
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file), fullPage: true })
      for (const r of Array.isArray(requirement) ? requirement : [requirement]) record({ requirement: r, screen, state, viewport: v.name, theme, file })
    }
  }
}

async function stubRun(page: Page, card: Scorecard | null, opts: { failed?: boolean; challenges?: unknown[]; seen?: SeenBefore } = {}) {
  const detail = buildRun({ ticket: TICKET, seq: 1, status: opts.failed ? 'failed' : 'succeeded', retries: {}, issue: { number: 1200, title: 'Show the Challenger view', url: '' }, branch: 'mifal/issue-1200' }, buildSteps())
  await page.route('**/api/features', json(FEATURES))
  await page.route(`**/api/repos/alpha/runs/${TICKET}/1`, json(detail))
  await page.route(`**/api/repos/alpha/runs?ticket=${TICKET}`, json([]))
  await page.route(`**/api/repos/alpha/runs/${TICKET}/1/events`, json([]))
  await page.route(`**/api/repos/alpha/scorecards/${TICKET}/1`, card ? json(makeScorecardOut(card, opts.seen)) : json({ detail: 'no finished run' }, 404))
  await page.route('**/api/repos/alpha/challenges?target=run', json(opts.challenges ?? []))
  await page.route('**/api/repos/alpha/challenges/budget', json(BUDGET))
}

async function openRun(page: Page) {
  await page.goto(rp(`/runs/${TICKET}/1`))
  await expect(page.getByTestId('challenger-view')).toBeVisible()
}

test.describe('Challenger view panel on the run page', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  const shotRun = async (page: Page, req: string | string[], state: string, verdict: string) => {
    await openRun(page)
    await shoot(page, req, 'run-page-challenger-s-view-panel', state, async () => {
      await expect(page.getByTestId('challenger-view')).toBeVisible()
      await page.getByTestId('challenger-view').scrollIntoViewIfNeeded()
      if (verdict) await expect(page.getByTestId('challenger-verdict')).toHaveAttribute('data-verdict', verdict)
    })
  }

  test('R25 clean pass', async ({ page }) => {
    await stubRun(page, makeScorecard())
    await shotRun(page, 'R25', 'clean-pass', 'clean')
    await expect(page.getByTestId('challenger-verdict')).toContainText('Clean pass')
  })

  test('R26 passed with rework', async ({ page }) => {
    await stubRun(page, makeScorecard(REWORK))
    await shotRun(page, 'R26', 'passed-with-rework', 'rework')
    await expect(page.getByTestId('cv-origin')).toContainText('Rework started')
    await expect(page.getByTestId('cv-origin')).toContainText('the plan')
  })

  test('R27 failed with class and first cause, seen N times before', async ({ page }) => {
    const seen: SeenBefore = { count: 6, days: 30, runs: ['1181', '1179', '1172', '1164', '1139', '1121'].map((t, i) => ({ ticket: t, seq: 1, finished_at: `2026-12-${19 - i}T10:00:00Z` })) }
    await stubRun(page, makeScorecard(FAILED), { failed: true, seen })
    await shotRun(page, ['R27', 'D21'], 'failed-with-class-and-first-cause-seen-n', 'failed')
    await expect(page.getByTestId('challenger-failed')).toContainText('Classchecks failed')
    await expect(page.getByTestId('challenger-failed')).toContainText('First causechecks failed: tests')
    await expect(page.getByTestId('cv-seen')).toContainText('6 times in 30 days')
    await expect(page.getByTestId('cv-seen').getByRole('link')).toHaveCount(6)
    await expect(page.getByTestId('challenger-view')).toContainText('Scorecard · no model · $0.00')
  })

  test('R28 after a look', async ({ page }) => {
    await stubRun(page, makeScorecard(REWORK), { challenges: [{ ...YOUR_CALL_CARD, evidence: [{ type: 'run', ref: `${TICKET}/1`, fact: 'x' }] }] })
    await shotRun(page, ['R28', 'D23'], 'after-a-look', 'rework')
    await expect(page.getByTestId('cv-look')).toContainText('The Challenger looked')
    await expect(page.getByTestId('cv-look')).toContainText(YOUR_CALL_CARD.title)
  })

  test('R29 run from before the feature', async ({ page }) => {
    await stubRun(page, null)
    await shotRun(page, 'R29', 'run-from-before-the-feature', '')
    await expect(page.getByTestId('challenger-not-scored')).toContainText('Not scored')
    await expect(page.getByTestId('make-scorecard')).toHaveText('Make scorecard · free')
  })

  test('R30 phone: the panel reads well at 360 wide', async ({ page }) => {
    await stubRun(page, makeScorecard(FAILED), { failed: true })
    await shotRun(page, 'R30', 'phone', 'failed')
    await page.setViewportSize({ width: 360, height: 780 })
    const box = await page.getByTestId('challenger-view').boundingBox()
    expect(box!.x).toBeGreaterThanOrEqual(0)
    expect(box!.x + box!.width).toBeLessThanOrEqual(360)
  })

  test('R60 scorecard rows: every part of the scorecard is shown', async ({ page }) => {
    await stubRun(page, makeScorecard(REWORK))
    await shotRun(page, 'R60', 'passed-with-rework', 'rework')
    const panel = page.getByTestId('challenger-view')
    await expect(panel.getByTestId('cv-questions')).toContainText('settled by you 2, the Coder 1')
    await expect(panel.getByTestId('cv-code')).toContainText('3')
    await expect(panel.getByTestId('cv-checks')).toContainText('tests 2')
    await expect(panel.getByTestId('cv-serious')).toContainText('1 fixed, 1 not confirmed')
    await expect(panel.getByTestId('cv-help')).toContainText('Manager 1')
    await expect(panel.getByTestId('cv-cost')).toContainText('Cost by role')
    await expect(panel.getByTestId('challenger-verdict')).toHaveText('Passed with rework')
    await expect(panel).toContainText('35% of the cost was rework')
    await expect(panel.getByTestId('cv-origin')).toContainText('the plan')
  })
})

test.describe('Bugs found after merge on Triage', () => {
  test.describe.configure({ mode: 'serial' })
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  const base = (over: Partial<Regression> = {}): Regression => ({
    number: 7, caused_by: null, source: null, computed_at: '2026-12-21T10:00:00+00:00', events: [], blocked: null,
    candidates: [{ ticket: 41, pr: 3, sha: 'abc', files: ['parser.py'], reason: 'touched parser.py' }, { ticket: 42, pr: 4, sha: 'def', files: [], reason: 'same module' }],
    guess: { ticket: 41, why: 'it changed the parser this bug is in', cost_usd: 0.02 }, ...over,
  })

  async function stubTriage(page: Page) {
    let current = base()
    const done = (caused_by: number, kind: string) => {
      current = base({ caused_by, source: 'owner', events: [{ id: 1, at: new Date().toISOString(), kind, who: 'dana', caused_by, source: 'owner', why: '' }] })
      return { number: 7, caused_by, source: 'owner' }
    }
    await page.route('**/api/features', json(FEATURES))
    await page.route('**/api/triage', json(makeTriage([makeTicket({ repo: 'alpha', number: 7, title: 'Refund total is wrong after a retry', labels: ['bug'] }), makeTicket({ repo: 'alpha', number: 8, title: 'Add a dark theme', labels: ['feature'] })])))
    await page.route('**/api/repos/alpha/challenges/budget', json(BUDGET))
    await page.route('**/api/repos/alpha/challenges/regressions/7', (route) => route.fulfill({ json: current }))
    await page.route('**/api/repos/alpha/challenges/regressions/7/confirm', (route) => route.fulfill({ json: done(41, 'confirmed') }))
    await page.route('**/api/repos/alpha/challenges/regressions/7/change', (route) => route.fulfill({ json: done(42, 'changed') }))
    await page.route('**/api/repos/alpha/challenges/regressions/7/not-regression', (route) => route.fulfill({ json: done(0, 'not_regression') }))
  }
  const open = async (page: Page) => {
    await stubTriage(page)
    await page.goto('/triage')
    await expect(page.getByTestId('regression-why')).toBeVisible()
  }
  const shotTriage = (page: Page, req: string, state: string, shown: string) =>
    shoot(page, req, 'triage-bugs-found-after-merge', state, async () => { await expect(page.getByTestId(shown)).toBeVisible(); await page.getByTestId('triage-bugs').scrollIntoViewIfNeeded() })

  test('R48 guess shown', async ({ page }) => {
    await open(page)
    await expect(page.getByTestId('triage-bug-row')).toHaveCount(1)
    await expect(page.getByTestId('regression-why')).toContainText('#41')
    await shotTriage(page, 'R48', 'guess-shown', 'regression-why')
    await expect(page.getByTestId('regression-actions').getByRole('button', { name: 'Confirm #41' })).toBeVisible()
    await expect(page.getByTestId('regression-actions').getByRole('button', { name: 'Change…' })).toBeVisible()
    await shoot(page, 'D25', 'triage', 'agents-guess', async () => { await expect(page.getByTestId('regression-why')).toBeVisible(); await page.getByTestId('triage-bugs').scrollIntoViewIfNeeded() })
  })

  test('R49 confirmed', async ({ page }) => {
    await open(page)
    await page.getByRole('button', { name: 'Confirm #41' }).click()
    await expect(page.getByTestId('regression-result')).toContainText('Confirmed #41')
    await shotTriage(page, 'R49', 'confirmed', 'regression-result')
  })

  test('R50 changed', async ({ page }) => {
    await open(page)
    await page.getByTestId('regression-actions').getByRole('button', { name: 'Change…', exact: true }).click()
    await page.getByRole('button', { name: /Use #42/ }).click()
    await expect(page.getByTestId('regression-result')).toContainText('Changed to #42')
    await shotTriage(page, 'R50', 'changed', 'regression-result')
  })

  test('R51 not a regression', async ({ page }) => {
    await open(page)
    await page.getByRole('button', { name: 'Not a regression' }).click()
    await expect(page.getByTestId('regression-result')).toContainText('Not a regression')
    await shotTriage(page, 'R51', 'not-a-regression', 'regression-result')
  })
})

// D21: the links and the budget below the panel are gone, on the run page and on Triage.
test.describe('Challenger links', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop flow')

  test('the panel has no links or budget below it', async ({ page }) => {
    await stubRun(page, makeScorecard())
    await openRun(page)
    await expect(page.getByTestId('challenger-footer')).toHaveCount(0)
    await expect(page.locator('#budget-meter')).toHaveCount(0)
    await expect(page.getByTestId('budget-meter')).toHaveCount(0)
  })
})
