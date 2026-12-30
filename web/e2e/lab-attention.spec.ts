// Lab entries on the Attention page (#1424, design #1408): a waiting and an ended experiment in the Inbox, the two links that lead
// there, and the toggle off. The APIs are answered from the page, so each state is exact and nothing is paid. Screenshots (the whole
// page; 360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts.
import { expect, test, type Page, type Route } from '@playwright/test'
import { makeAttention, makeItem } from '../src/features/inbox/fixtures'
import { MANY, labDetail, labResult } from '../src/features/lab/fixtures'
import type { AttentionItem } from '../src/lib/api/types'
import { rp } from './helpers'
import { shoot } from './spec-shots'

// a route handler that calls route.fetch() must not outlive the test ("route.fetch: Test ended")
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json

const TOGGLE = 'mifal-1384-lab'
const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body })

const QUESTION = makeItem({
  id: 'q298', kind: 'question', action: 'answer', repo: 'alpha', repo_name: 'alpha', issue_number: 298, title: 'The Planner has a question',
  since: '2026-12-24T09:00:00+00:00', summary: 'Let a buyer change the delivery address after paying', link: '/r/alpha/runs/298/1',
})
const WAITING: AttentionItem = makeItem({
  id: 'lab15', kind: 'lab', action: 'review_experiment', repo: 'alpha', repo_name: 'alpha', issue_number: null, since: '2026-12-23T09:00:00+00:00',
  title: 'Does high effort still help the Planner name the right files, on other tickets?', summary: 'Experiment 15 waits for your approval, up to $26.00. Nothing is spent until you sign.',
  link: '/r/alpha/lab/15',
  lab: { experiment_id: 15, question: 'Does high effort still help the Planner name the right files, on other tickets?', budget_usd: 26, spent_usd: 0, verdict: null, result: null, change: { field: 'planner_effort', a: 'medium', b: 'high' }, min_difference: 0.05 },
})
const ENDED: AttentionItem = makeItem({
  id: 'lab13', kind: 'lab', action: 'read_verdict', repo: 'alpha', repo_name: 'alpha', issue_number: null, since: '2026-12-22T09:00:00+00:00',
  title: 'Does Sonnet 5.6 name the right files more often than Haiku 5.5?', summary: 'Experiment 13 has a verdict and waits for your decision.', link: '/r/alpha/lab/13',
  lab: { experiment_id: 13, question: 'Does Sonnet 5.6 name the right files more often than Haiku 5.5?', budget_usd: 14, spent_usd: 9.84, verdict: 'clear', result: labResult('clear'), change: { field: 'planner_model', a: 'Haiku 5.5', b: 'Sonnet 5.6' }, min_difference: 0.05 },
})

/** The Lab toggle on (or off), the attention list and, while on, the Lab pages' own data. Returns the paths that contain `/lab`. */
async function setup(page: Page, items: AttentionItem[], on = true) {
  const labCalls: string[] = []
  page.on('request', (r) => { const p = new URL(r.url()).pathname; if (p.startsWith('/api/') && p.includes('/lab')) labCalls.push(p) })
  await page.route('**/api/features', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    const real = (await (await route.fetch()).json()) as { toggles: { name: string; state: string }[] }
    await json(route, { ...real, toggles: real.toggles.map((t) => (t.name === TOGGLE ? { ...t, state: on ? 'on' : 'off' } : t)) })
  })
  await page.route('**/api/attention**', (route) => json(route, makeAttention([...items])))
  await page.route('**/api/repos/alpha/lab/experiments', (route) => json(route, MANY))
  await page.route(/\/api\/repos\/alpha\/lab\/experiments\/(\d+)$/, (route) => json(route, labDetail({ id: Number(/(\d+)$/.exec(new URL(route.request().url()).pathname)![1]) })))
  return labCalls
}

const rows = (page: Page) => page.getByTestId('inbox-row')
const lab = (page: Page, n: number) => rows(page).filter({ hasText: `experiment ${n}` })
const noSideways = (page: Page) => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)

test('Any screen · Attention → Attention page entry', async ({ page }) => {
  await setup(page, [QUESTION, WAITING])
  await page.goto(rp('/lab'))
  await page.locator('a[data-action="open-attention"]:visible').first().click()
  await expect(page).toHaveURL(/\/inbox$/)
  await expect(page.locator('[data-kind="lab"]')).toBeVisible()
})

test('Any screen · mifal → Attention page entry', async ({ page }) => {
  await setup(page, [QUESTION, WAITING])
  await page.goto(rp('/lab'))
  await page.locator('a[data-action="home"]:visible').first().click()
  await expect(page).toHaveURL(/\/inbox$/)
  await expect(page.locator('[data-kind="lab"]')).toBeVisible()
})

test('Attention page entry · waiting for approval (R30, R115, R116, R117)', async ({ page }) => {
  await setup(page, [QUESTION, WAITING])
  await page.goto('/inbox')
  const row = lab(page, 15)
  await expect(row).toBeVisible()
  await expect(row.getByTestId('inbox-kind')).toHaveText('Lab, experiment 15 · 23 Dec 2026') // R116
  await expect(row.getByTestId('inbox-title')).toHaveText('Waits for your approval, up to $26.00')
  await expect(row.getByTestId('inbox-question')).toHaveText('Does high effort still help the Planner name the right files, on other tickets?')
  await expect(row.getByTestId('inbox-summary')).toHaveText('Nothing is spent until you sign.')
  const button = row.getByTestId('inbox-action')
  await expect(button).toHaveText('Review and sign')
  // R115: a solid primary button, not the outline of the other rows
  const bg = (loc: ReturnType<Page['locator']>) => loc.evaluate((el) => getComputedStyle(el).backgroundColor)
  const plain = await bg(rows(page).filter({ hasText: 'The Planner has a question' }).getByTestId('inbox-action'))
  expect(await bg(button)).not.toBe(plain)
  expect(await bg(button)).not.toBe('rgba(0, 0, 0, 0)')
  // R117: the same card as the other rows
  const card = (r: ReturnType<typeof rows>) => r.evaluate((el) => `${getComputedStyle(el).borderTopWidth} ${getComputedStyle(el).borderRadius} ${getComputedStyle(el).boxShadow}`)
  expect(await card(row)).toBe(await card(rows(page).filter({ hasText: 'The Planner has a question' })))
  const shots = async () => { await expect(row).toBeVisible(); await noSideways(page) }
  await shoot(page, ['R30', 'R115', 'R116', 'R117'], 'attention-page-entry', 'waiting-for-approval', shots)
})

test('Attention page entry · ended (R31, R115, R116, R117)', async ({ page }) => {
  await setup(page, [QUESTION, ENDED])
  await page.goto('/inbox')
  const row = lab(page, 13)
  await expect(row).toBeVisible()
  await expect(row.getByTestId('inbox-kind')).toHaveText('Lab, experiment 13 · 22 Dec 2026')
  await expect(row.getByTestId('inbox-title')).toHaveText('Verdict: clear difference')
  await expect(row.getByTestId('inbox-question')).toHaveText('Does Sonnet 5.6 name the right files more often than Haiku 5.5?')
  await expect(row.getByTestId('inbox-summary')).toContainText('It cost $9.84.')
  await expect(row.getByTestId('inbox-action')).toHaveText('Read the verdict')
  await shoot(page, ['R31', 'R115', 'R116', 'R117'], 'attention-page-entry', 'ended', async () => { await expect(row).toBeVisible(); await noSideways(page) })
})

test('Review and sign / Read the verdict open the matching Lab page (R118)', async ({ page }) => {
  await setup(page, [WAITING, ENDED])
  await page.goto('/inbox')
  await lab(page, 15).getByTestId('inbox-action').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab\/15$/)
  await page.goto('/inbox')
  await lab(page, 13).getByTestId('inbox-action').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab\/13$/)
})

test('an entry is gone once the list no longer has it', async ({ page }) => {
  const items = [WAITING] // setup answers from this array, so emptying it empties the list
  await setup(page, items)
  await page.goto('/inbox')
  await expect(rows(page)).toHaveCount(1)
  items.length = 0
  await page.reload()
  await page.waitForLoadState('networkidle') // the routed features request ends before the test does
  await expect(page.locator('[data-kind="lab"]')).toHaveCount(0)
})

test('with the Lab off the logo still opens Ideas, and no Lab request is made', async ({ page }) => {
  const labCalls = await setup(page, [QUESTION], false)
  await page.goto('/inbox')
  await expect(rows(page)).toHaveCount(1)
  await expect(page.locator('a[data-action="home"]')).toHaveCount(0)
  await expect(page.locator('a[data-action="nav"]:visible').first()).toHaveAttribute('href', /\/ideas$/)
  expect(labCalls).toEqual([])
})
