// The Challenger page, its cards, the budget page and the settings section (#1201, docs/challenger.md). The challenge
// API is stubbed per state so each state is exact; the store and the budget ledger are covered by the server tests.
// Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts.
import { expect, test, type Page } from '@playwright/test'
import { APPLIED_OWNER_CARD, BUDGET_AT, BUDGET_NEAR, BUDGET_UNDER, CLOSED_CARDS, DONE_BY_CHALLENGER_CARD, FEW, FORTY, NEW_CARD, OWNER_CARD, TESTING_CARD, YOUR_CALL_CARD } from '../src/features/challenger/fixtures'
import type { Challenge, ChallengeBudget, ChallengeLastLook } from '../src/lib/api/types'
import { rp } from './helpers'
import { shoot } from './spec-shots'

interface State { challenges: Challenge[]; budget: ChallengeBudget; dropped: number; lastLook: ChallengeLastLook | null }

async function stub(page: Page, s: Partial<State> = {}) {
  const st: State = { challenges: FEW, budget: BUDGET_UNDER, dropped: 0, lastLook: null, ...s }
  await page.route('**/api/repos/alpha/challenges**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/budget')) return route.fulfill({ json: st.budget })
    if (path.endsWith('/last-look')) return route.fulfill({ json: st.lastLook })
    if (path.endsWith('/dropped')) return route.fulfill({ json: { dropped: st.dropped } })
    return route.fulfill({ json: st.challenges })
  })
}

const challenger = (page: Page, query = '') => page.goto(`${rp('/challenger')}${query}`)
const shown = (page: Page, testId: string) => async () => { await expect(page.getByTestId(testId).first()).toBeVisible() }

// One worker writes the shots index (spec-shots.ts), as in idea-detail.spec.ts.
test.describe.configure({ mode: 'serial' })

test.describe('Challenger page', () => {
  test('R1 just turned on, nothing to doubt', async ({ page }) => {
    await stub(page, { challenges: [] })
    await challenger(page)
    await shoot(page, 'R1', 'challenger-page', 'just-turned-on-nothing-to-doubt', shown(page, 'challenger-on-banner'))
    await expect(page.getByTestId('challenger-numbers')).toContainText('0 open')
  })

  test('R2 a few challenges', async ({ page }) => {
    await stub(page)
    await challenger(page)
    await shoot(page, 'R2', 'challenger-page', 'a-few-challenges', shown(page, 'challenge-145'))
    await expect(page.getByTestId('challenger-numbers')).toContainText('6 open')
    await expect(page.getByTestId('challenger-numbers')).toContainText('2 waiting for you')
  })

  test('R3 and R66 forty challenges, with the real numbers of 22 Nov to 20 Dec', async ({ page }) => {
    await stub(page, { challenges: FORTY })
    await challenger(page)
    await shoot(page, 'R3', 'challenger-page', '40-challenges', shown(page, 'challenge-145'))
    await shoot(page, 'R66', 'challenger-page', '40-challenges-demo-data', shown(page, 'challenge-145'))
  })

  test('R4 filtered by target', async ({ page }) => {
    await stub(page, { challenges: FORTY })
    await challenger(page)
    await page.getByTestId('filter-brain').click()
    await expect(page.getByTestId('filter-brain')).toHaveAttribute('aria-pressed', 'true')
    await shoot(page, 'R4', 'challenger-page', 'filtered-by-target', async () => {
      await expect(page.getByTestId('filter-brain')).toHaveAttribute('aria-pressed', 'true')
      await expect(page.locator('[data-testid="card-target"]:not(:has-text("Brain"))')).toHaveCount(0)
    })
  })

  test('R5 the budget meter under, near and at the cap; at the cap paid work stops and free work goes on', async ({ page }) => {
    for (const [b, state, level] of [[BUDGET_UNDER, 'budget-under-cap', 'under'], [BUDGET_NEAR, 'budget-near-cap', 'near'], [BUDGET_AT, 'budget-under-cap-near-cap-at-cap-with-paid-work-stopped', 'at']] as const) {
      await page.unroute('**/api/repos/alpha/challenges**')
      await stub(page, { budget: b })
      await challenger(page)
      await shoot(page, 'R5', 'challenger-page', state, async () => {
        await expect(page.getByTestId('budget-meter')).toHaveAttribute('data-level', level)
        await expect(page.getByTestId('meter-rule')).toHaveCount(0) // D2: no line about the cap in the meter
      })
    }
    await expect(page.getByTestId('cap-banner')).toContainText('Free work goes on')
  })

  test('R6 phone', async ({ page }) => {
    await stub(page, { challenges: FORTY })
    await challenger(page)
    await shoot(page, 'R6', 'challenger-page', 'phone', shown(page, 'challenger-numbers'))
    await page.setViewportSize({ width: 360, height: 780 })
    await expect(page.getByTestId('column-tabs')).toBeVisible() // D5: the board on a phone, one column at a time
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  })
})

test.describe('Challenge card', () => {
  const one = async (page: Page, c: Challenge[], requirement: string, state: string, footer: string) => {
    await stub(page, { challenges: c })
    await challenger(page, '?view=list')
    await shoot(page, requirement, 'challenge-card', state, async () => {
      await expect(page.getByTestId('card-footer').first()).toContainText(footer)
    })
  }
  test('R7 New', ({ page }) => one(page, [NEW_CARD], 'R7', 'new', 'Opened'))
  test('R8 Testing', ({ page }) => one(page, [TESTING_CARD], 'R8', 'testing', 'Fact check ran'))
  test('R9 Your call', ({ page }) => one(page, [YOUR_CALL_CARD], 'R9', 'your-call', 'Waiting'))
  test('R10 Applied by owner', ({ page }) => one(page, [APPLIED_OWNER_CARD], 'R10', 'applied-by-owner', 'Applied by you'))
  test('R11 Done by Challenger with Undo', async ({ page }) => {
    await one(page, [DONE_BY_CHALLENGER_CARD], 'R11', 'done-by-challenger-with-undo', 'Done by Challenger')
    await expect(page.getByTestId('card-undo')).toBeVisible()
  })
  test('R12 Closed: worked, did not work, dismissed, not proven', async ({ page }) => {
    await stub(page, { challenges: CLOSED_CARDS })
    await challenger(page, '?view=list')
    await shoot(page, 'R12', 'challenge-card', 'closed-worked-did-not-work-dismissed-not-proven', async () => {
      const footers = page.getByTestId('card-footer')
      await expect(footers).toHaveCount(4)
      for (const outcome of ['Worked', 'Did not work', 'Dismissed', 'Not proven']) await expect(footers.filter({ hasText: outcome })).toHaveCount(1)
    })
  })
  test('R13 About the owner', ({ page }) => one(page, [OWNER_CARD], 'R13', 'about-the-owner', 'Waiting'))
  test('R61 evidence level and the fact check script, expected and last result', async ({ page }) => {
    await one(page, [TESTING_CARD], 'R61', 'fact-check-script', 'Fact check ran')
    await expect(page.getByTestId('card-fact-checks')).toHaveCount(0) // the script is only in the drawer
    await expect(page.getByTestId('chip-evidence')).toContainText('Fact check · running')
  })
  test('R62 cost today, expected effect and the deadline after apply', async ({ page }) => {
    await one(page, [APPLIED_OWNER_CARD], 'R62', 'cost-and-expected-effect', 'Applied by you')
    await expect(page.getByTestId('chip-cost')).toHaveText('$15.80/wk')
    await expect(page.getByTestId('card-effect')).toHaveCount(0) // the expected effect is in the drawer
  })
})

test.describe('Budget', () => {
  test('R23 under the cap', async ({ page }) => {
    await stub(page, { budget: BUDGET_UNDER })
    await page.goto(rp('/challenger/budget'))
    await shoot(page, 'R23', 'budget', 'under-cap', shown(page, 'budget-by-kind'))
    await expect(page.getByTestId('budget-meter')).toHaveAttribute('data-level', 'under')
  })
  test('R24 at the cap', async ({ page }) => {
    await stub(page, { budget: BUDGET_AT })
    await page.goto(rp('/challenger/budget'))
    await shoot(page, 'R24', 'budget', 'at-cap', shown(page, 'cap-banner'))
    await expect(page.getByTestId('budget-meter')).toHaveAttribute('data-level', 'at')
  })
  test('R63 the week against the cap, by kind and challenge, and the past weeks', async ({ page }) => {
    await stub(page, { budget: BUDGET_NEAR })
    await page.goto(rp('/challenger/budget'))
    await shoot(page, 'R63', 'budget', 'spent-against-cap-and-past-weeks', shown(page, 'budget-weeks'))
    await expect(page.getByTestId('week-bar')).toHaveCount(7)
    await expect(page.getByTestId('ledger-row')).toHaveCount(3)
  })
  test('the meter opens the budget page', async ({ page }) => {
    await stub(page)
    await challenger(page)
    await page.getByTestId('budget-meter').click()
    await expect(page).toHaveURL(/\/r\/alpha\/challenger\/budget$/)
    await expect(page.getByTestId('budget-by-kind')).toBeVisible()
  })
})

test.describe('Errors and edges', () => {
  test('R54 look failed', async ({ page }) => {
    await stub(page, { lastLook: { run: '12/1', at: '2026-12-20T10:00:00+00:00', outcome: 'failed', reason: 'The model timed out after 240 s.', cost_usd: 0.31 } })
    await challenger(page)
    await shoot(page, 'R54', 'errors-and-edges', 'look-failed', shown(page, 'look-failed-banner'))
    await expect(page.getByTestId('look-failed-banner')).toContainText('Nothing changed')
  })
  test('R55 cap reached during a look', async ({ page }) => {
    await stub(page, { budget: BUDGET_AT })
    await challenger(page)
    await shoot(page, 'R55', 'errors-and-edges', 'cap-reached-during-a-look', shown(page, 'cap-banner'))
    await expect(page.getByTestId('cap-message')).toContainText('the weekly cap of $25.00 is reached')
  })
  test('R59 challenges dropped for missing evidence', async ({ page }) => {
    await stub(page, { dropped: 3 })
    await challenger(page)
    await shoot(page, 'R59', 'errors-and-edges', 'challenges-dropped-for-missing-evidence', shown(page, 'dropped-banner'))
    await expect(page.getByTestId('dropped-banner')).toContainText('3 challenges dropped')
  })
})

test.describe('Settings: Challenger section', () => {
  const toggles = (state: 'on' | 'off') => ({
    toggles: [{ name: 'mifal-1204-challenger', description: '', state, ticket: null, pr: null, created_at: '2026-12-01T00:00:00Z', changed_at: '2026-12-01T00:00:00Z', changed_by: 'owner', declared: true, cleanup: false }],
    new: [],
  })
  for (const [req, state] of [['R52', 'on'], ['R53', 'off']] as const) {
    test(`${req} ${state}`, async ({ page }) => {
      await page.route('**/api/features', (route) => route.fulfill({ json: toggles(state) }))
      await page.goto('/settings')
      await shoot(page, req, 'settings-challenger-section', state, async () => {
        const section = page.locator('#challenger')
        await section.scrollIntoViewIfNeeded()
        await expect(page.getByTestId('settings-challenger-on')).toHaveAttribute('aria-checked', state === 'on' ? 'true' : 'false')
        await expect(page.getByTestId('settings-challenger-cap-input')).toHaveValue('25')
      })
    })
  }
})
