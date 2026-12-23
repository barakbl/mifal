// The Brain section of the dashboard (#1357, docs/dashboard.md "Brain"). The numbers are answered from the page
// (`page.route`) so the state is exact. Checked at 390 px and desktop, light and dark: no sideways scroll, the chart has a
// text alternative, and a number opens its list on the Knowledge page.
import { expect, test, type Page, type Route } from '@playwright/test'

const json = (route: Route, body: unknown) => route.fulfill({ status: 200, json: body })
const KEYS = [
  'notes.start', 'notes.end', 'entered.total', 'entered.owner', 'entered.judge', 'entered.evidence', 'entered.not_recorded',
  'left.total', 'left.recheck', 'left.use', 'left.challenger', 'left.owner', 'left.not_recorded',
  'not_let_in.owner', 'not_let_in.judge', 'not_let_in.evidence', 'not_let_in.expired', 'waiting.owner', 'waiting.second_run',
  'help.reached', 'help.unused', 'help.failures', 'help.with_note', 'help.missed',
  'judge.let_in', 'judge.let_in_wrong', 'judge.dropped', 'judge.dropped_overruled',
]
const COUNTS: Record<string, number | null> = {
  'entered.total': 9, 'entered.owner': 4, 'entered.judge': 5, 'entered.evidence': null, 'not_let_in.owner': 3, 'not_let_in.judge': 2,
  'left.total': 2, 'left.recheck': 1, 'left.owner': 1, 'waiting.owner': 2, 'judge.let_in': 41, 'judge.let_in_wrong': 3, 'judge.dropped': 5, 'judge.dropped_overruled': 1,
}
const stats = (over: Record<string, unknown> = {}) => ({
  from: '2026-12-16T00:00:00+00:00', to: '2026-12-23T00:00:00+00:00', empty: false,
  totals: { start: 40, entered: 9, left: 2, end: 47 },
  numbers: KEYS.map((key) => ({
    key, count: key in COUNTS ? COUNTS[key] : 0, recorded_since: key === 'entered.owner' ? '2026-12-20T00:00:00Z' : null,
    reasons: key === 'not_let_in.owner' ? [{ code: 'out_of_date', count: 2 }, { code: 'wrong', count: 1 }] : [],
  })),
  weeks: [
    { week: '2026-12-14', entered: 6, left: 1, notes: 45 },
    { week: '2026-12-21', entered: 3, left: 1, notes: 47 },
  ],
  too_few_failures: true, judge_shown: true, items: null, ...over,
})

async function stub(page: Page, body: unknown) {
  await page.route((u) => u.pathname === '/api/dashboard/brain', (r) => json(r, body))
}

async function noSideways(page: Page, label: string) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)
  expect(wide, `${label} scrolls sideways`).toBe(false)
}

for (const [name, size] of [['390', { width: 390, height: 780 }], ['desktop', { width: 1280, height: 860 }]] as const) {
  for (const theme of ['light', 'dark'] as const) {
    test(`the Brain section at ${name}, ${theme}`, async ({ page }) => {
      await page.setViewportSize(size)
      await page.emulateMedia({ colorScheme: theme })
      await stub(page, stats())
      await page.goto('/dashboard')
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      const section = page.getByTestId('brain-section')
      await expect(section.getByTestId('brain-totals')).toBeVisible({ timeout: 30_000 })
      await expect(section.getByTestId('brain-judge')).toContainText('3 of 41')
      await expect(section.getByTestId('brain-entered.evidence')).toContainText('not recorded')
      await expect(section.getByTestId('brain-too-few')).toContainText('too few to tell')
      await expect(section.getByTestId('brain-chart')).toHaveAttribute('role', 'img')
      await expect(section.getByTestId('brain-chart')).toHaveAttribute('aria-label', /week of 14 Dec, 6 in, 1 out, 45 notes/)
      await section.scrollIntoViewIfNeeded()
      await noSideways(page, `dashboard brain ${name} ${theme}`)
    })
  }
}

test('a number opens its list on the Knowledge page', async ({ page }) => {
  await stub(page, stats({ items: [{ repo: 'alpha', id: 'repos/acme/widgets/gotchas/one', title: 'Run one test with the long fixture name', at: '2026-12-18T10:00:00Z', reason: null, exists: false }] }))
  await page.goto('/dashboard')
  await page.getByTestId('brain-entered.judge').getByRole('link').click()
  await expect(page).toHaveURL(/\/r\/[^/]+\/knowledge\?view=history&list=entered\.judge/)
  await expect(page.getByRole('heading', { name: 'Let in by the judge' })).toBeVisible()
  await expect(page.getByTestId('brain-history-item')).toHaveCount(1)
  await page.getByTestId('brain-history-back').click()
  await expect(page).toHaveURL(/\/dashboard/)
})

test('an empty brain is one sentence, no chart; the judge is hidden while Auto was never on', async ({ page }) => {
  await stub(page, stats({ empty: true, weeks: [], totals: { start: 0, entered: 0, left: 0, end: 0 } }))
  await page.goto('/dashboard')
  await expect(page.getByTestId('brain-empty')).toBeVisible({ timeout: 30_000 })
  await expect(page.getByTestId('brain-chart')).toHaveCount(0)
  await page.unroute((u) => u.pathname === '/api/dashboard/brain')
  await stub(page, stats({ judge_shown: false }))
  await page.reload()
  await expect(page.getByTestId('brain-totals')).toBeVisible({ timeout: 30_000 })
  await expect(page.getByTestId('brain-judge')).toHaveCount(0)
})
