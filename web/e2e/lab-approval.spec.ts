// The experiment timeline and the approval step (#1419, design #1408): the five states of "Experiment before approval", the two
// flows that leave it (Not now, Repeats experiment), and the interactions. The Lab API is answered from the page, so each state is
// exact and nothing is paid. Screenshots (the whole page; 360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts.
import { expect, test, type Page, type Route } from '@playwright/test'
import { labDetail, labEnded, MANY } from '../src/features/lab/fixtures'
import { rp } from './helpers'
import { shoot } from './spec-shots'

// a route handler that calls route.fetch() must not outlive the test ("route.fetch: Test ended")
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json

const TOGGLE = 'mifal-1384-lab'
const LIST = '**/api/repos/alpha/lab/experiments'
const DETAIL = /\/api\/repos\/alpha\/lab\/experiments\/(\d+)$/
const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body })
const row = (id: number) => MANY.items.find((e) => e.id === id)!

/** The experiment the page reads: 67 waits for approval (it repeats 12), 68 is a complete draft, the rest ended. */
function detailOf(id: number) {
  const r = row(id)
  const base = { id, question: r.question, updated: r.updated, replicates: r.replicates }
  if (id === 68) {
    return labDetail({
      ...base, state: 'draft', replicates: null, budget_usd: 20, tickets: 20, looks: [10, 20], min_difference: 0.05,
      background: 'Small tickets take most of the plans. Low effort costs less than half of high effort, but nobody has measured what is lost.',
      background_refs: ['Experiment 10'], other_explanations: 'Small tickets change few files, so one missed file weighs heavily.',
      h1: 'Low effort names the right files less often than high effort, even on small tickets.',
      h0: 'Both sides name the right files equally often. Any difference is chance.',
      change: { field: 'planner_effort', a: 'high', b: 'low' },
      sides: { a: { model: 'claude-opus-5-6', effort: 'high' }, b: { model: 'claude-opus-5-6', effort: 'low' } },
      estimate: {
        usd: 14.4, hours: 2.7, text: 'x', sides: { a: { basis: 'history', usd: 0.51, minutes: 4, samples: 34 }, b: { basis: 'history', usd: 0.21, minutes: 3, samples: 34 } },
      },
    })
  }
  if (id !== 67 && r.verdict) return labEnded(r.verdict, { ...base, state: 'decided' })
  return labDetail({ ...base, state: id === 67 ? 'waiting' : 'decided' })
}

async function lab(page: Page) {
  await page.route('**/api/features', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    const real = (await (await route.fetch()).json()) as { toggles: { name: string; state: string }[] }
    await json(route, { ...real, toggles: real.toggles.map((t) => (t.name === TOGGLE ? { ...t, state: 'on' } : t)) })
  })
  await page.route(LIST, (route) => json(route, MANY))
}

/** The Lab answers from fixtures; `posts` collects every request that writes. */
async function withLab(page: Page, detail: (route: Route, id: number) => Promise<void> | void = (route, id) => json(route, detailOf(id))) {
  await lab(page)
  const posts: string[] = []
  page.on('request', (r) => { if (r.method() !== 'GET' && new URL(r.url()).pathname.includes('/lab/')) posts.push(`${r.method()} ${new URL(r.url()).pathname}`) })
  await page.route(DETAIL, (route) => detail(route, Number(DETAIL.exec(new URL(route.request().url()).pathname)![1])))
  return posts
}

const noSideways = (page: Page) => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
const pane = (page: Page) => page.getByTestId('lab-pane')

test('Experiment before approval · draft (R6, R32, R33, R34, R44, R77, R78, R79)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/68'))
  const timeline = page.getByTestId('lab-timeline')
  await expect(timeline).toBeVisible()
  await expect(pane(page).getByRole('heading', { level: 2 })).toHaveText('Is low effort enough for the Planner on small tickets?')
  // the five steps; Plan is the current one, Approval and the rest are later
  await expect(timeline.locator('[data-step]')).toHaveCount(5)
  expect(await timeline.locator('[data-step]').evaluateAll((els) => els.map((e) => e.getAttribute('data-kind')))).toEqual(['done', 'current', 'next', 'next', 'next'])
  // R77: the markers
  await expect(timeline.locator('[data-marker="done"]')).toHaveCount(1)
  expect(await timeline.locator('[data-marker="next"]').first().evaluate((m) => getComputedStyle(m).borderStyle)).toBe('dashed')
  // R32 to R34: the data of the plan, and the estimate with its source
  await expect(timeline).toContainText('Read: Experiment 10')
  await expect(timeline).toContainText('Low effort names the right files less often than high effort')
  await expect(timeline).toContainText('20, each planned once per side')
  await expect(timeline).toContainText('After 10 and 20 tickets')
  await expect(timeline).toContainText('5 points of file match')
  await expect(timeline).toContainText('About $14.40 and 2.7 hours')
  await expect(timeline).toContainText('A: $0.51 a plan, from 34 earlier plans with this model')
  await expect(timeline).toContainText('$20.00')
  // R44: the glossary term is explained where it appears
  await expect(timeline).toContainText('File match is how well the files named in the plan fit the files that were merged. 100 % is a perfect fit.')
  // R78: two equal cards side by side, A outlined and B filled
  const [a, b] = [timeline.locator('[data-side="A"]'), timeline.locator('[data-side="B"]')]
  await expect(a).toContainText('As it is now')
  await expect(b).toContainText('The change')
  const [boxA, boxB] = await Promise.all([a.boundingBox(), b.boundingBox()])
  expect(Math.abs(boxA!.y - boxB!.y)).toBeLessThan(2)
  expect(boxB!.x).toBeGreaterThan(boxA!.x)
  expect(await b.locator('span').first().evaluate((s) => getComputedStyle(s).backgroundColor)).not.toBe(await a.locator('span').first().evaluate((s) => getComputedStyle(s).backgroundColor))
  // R79: Move to approval (primary) and Edit draft
  await expect(page.locator('#ask-approval')).toHaveText('Move to approval')
  await expect(page.locator('#edit-draft')).toHaveText('Edit draft')
  await shoot(page, ['R6', 'R32', 'R33', 'R34', 'R77', 'R78', 'R79'], 'experiment-before-approval', 'draft', async () => {
    await expect(timeline).toBeVisible()
    await noSideways(page)
  })
})

test('Experiment before approval · waiting for approval (R7, R32, R33, R34, R77)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/67'))
  const review = page.getByTestId('lab-review')
  await expect(review).toBeVisible()
  expect(await page.getByTestId('lab-timeline').locator('[data-step]').evaluateAll((els) => els.map((e) => e.getAttribute('data-kind')))).toEqual(['done', 'done', 'current', 'next', 'next'])
  await expect(page.getByTestId('lab-summary-question')).toHaveText('Why it was asked and what is known')
  await expect(page.getByTestId('lab-summary-plan')).toHaveText('High effort against medium effort, 24 tickets')
  await expect(review).toContainText('Experiment 12 leaned towards high effort by 5.1 points')
  await expect(review).toContainText('About $19.92 and 3.5 hours')
  await expect(page.getByTestId('lab-max-spend')).toHaveText('$26.00')
  await expect(page.getByTestId('lab-summary-verdict')).toHaveText('Looked at after 12 and 24 tickets')
  await expect(pane(page).locator('a[data-action="open-experiment"]')).toHaveText('Repeats experiment 12')
  await shoot(page, ['R7', 'R32', 'R33', 'R34', 'R77'], 'experiment-before-approval', 'waiting-for-approval', async () => {
    await expect(review).toBeVisible()
    await noSideways(page)
  })
})

test('Experiment before approval · loading (R8, R81)', async ({ page }) => {
  let release: () => void = () => {}
  const gate = new Promise<void>((resolve) => { release = resolve })
  await withLab(page, async (route, id) => { await gate; await json(route, detailOf(id)) })
  await page.goto(rp('/lab/67'))
  const bones = page.getByTestId('lab-timeline-loading')
  await expect(bones).toBeVisible()
  await expect(bones.locator('[data-slot="skeleton"]')).toHaveCount(10)
  // the header is there already, from the list
  await expect(pane(page).getByRole('heading', { level: 2 })).toHaveText(row(67).question)
  await expect(page.getByTestId('lab-timeline')).toHaveCount(0)
  await shoot(page, ['R8', 'R81'], 'experiment-before-approval', 'loading', async () => {
    await expect(bones).toBeVisible()
    await noSideways(page)
  })
  release()
  await expect(page.getByTestId('lab-timeline')).toBeVisible()
})

test('Experiment before approval · error (R9)', async ({ page }) => {
  let fail = true
  await withLab(page, (route, id) => (fail ? json(route, { detail: 'error: the Lab did not answer within 10 seconds' }, 500) : json(route, detailOf(id))))
  await page.goto(rp('/lab/67'))
  const box = pane(page).getByTestId('lab-error')
  await expect(box).toBeVisible({ timeout: 20_000 })
  await expect(box).toContainText('This experiment could not be loaded.')
  await expect(box).toContainText('Nothing was approved and nothing was spent. Try again.')
  await expect(box).toContainText('error: the Lab did not answer within 10 seconds')
  await expect(pane(page).getByRole('heading', { level: 2 })).toHaveText(row(67).question) // the header stays
  await shoot(page, 'R9', 'experiment-before-approval', 'error', async () => {
    await expect(box).toBeVisible()
    await noSideways(page)
  })
  fail = false
  await box.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByTestId('lab-review')).toBeVisible()
})

test('Experiment before approval · confirm approval (R10, R49, R80)', async ({ page }) => {
  const posts = await withLab(page)
  await page.goto(rp('/lab/67'))
  await page.locator('#approve').click()
  const box = page.getByTestId('lab-confirm')
  await expect(page.locator('#confirm-title')).toHaveText('Spend up to $26.00?')
  await expect(box).toContainText('High effort against medium effort on 24 tickets. The estimate is $19.92 and 3.5 hours.')
  await expect(box).toContainText('The plan is locked and cannot be changed any more.')
  await expect(box).toContainText('It starts after experiment 66 ends.')
  await expect(box).toContainText('You can stop it at any time. What is spent by then stays spent.')
  await expect(page.locator('#confirm-approve')).toHaveText('Approve up to $26.00')
  await expect(page.locator('#cancel-approve')).toHaveText('Back to the review')
  expect(posts).toEqual([]) // nothing is sent before the second action
  await shoot(page, ['R10', 'R80'], 'experiment-before-approval', 'confirm-approval', async () => {
    await expect(box).toBeVisible()
    await noSideways(page)
  })
  expect(posts).toEqual([])
})

// -- flows ---------------------------------------------------------------------------------------------------------

test('Clicking Not now opens Experiment list (R61)', async ({ page }) => {
  const posts = await withLab(page)
  await page.goto(rp('/lab/67'))
  await page.locator('#not-now').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab$/)
  await expect(page.getByTestId('lab-list-pane')).toBeVisible()
  await expect(page.locator('#experiment-67').getByTestId('lab-chip')).toHaveText('Waits for you') // still waiting, not put back to draft
  expect(posts).toEqual([]) // no request: nothing is spent and nothing changes
})

test('Clicking Repeats experiment opens Experiment result (R63)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/67'))
  await pane(page).locator('a[data-action="open-experiment"]').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab\/12$/)
  await expect(pane(page).getByRole('heading', { level: 2 })).toHaveText(row(12).question)
  // the real result of experiment 12 (verdict `worse`), not the error box
  await expect(pane(page).getByTestId('verdict-result')).toBeVisible()
  await expect(pane(page).getByTestId('verdict-name')).toHaveText('B is worse')
  await expect(pane(page).getByTestId('lab-error')).toHaveCount(0)
  await expect(pane(page)).not.toContainText('mifal lab show')
})

// -- interactions --------------------------------------------------------------------------------------------------

test('A step folds and unfolds with its header (R82)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/67'))
  const plan = page.getByRole('button', { name: /Plan/ })
  await expect(plan).toHaveAttribute('aria-expanded', 'false')
  await expect(page.getByTestId('lab-summary-plan')).toBeVisible()
  await plan.click()
  await expect(plan).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByTestId('lab-summary-plan')).toHaveCount(0)
  await expect(page.locator('#' + (await plan.getAttribute('aria-controls')))).toContainText('Tickets')
  await plan.click()
  await expect(plan).toHaveAttribute('aria-expanded', 'false')
})

test('Move to approval takes a draft to the approval step (R83)', async ({ page }) => {
  let moved = false
  const posts = await withLab(page, (route, id) => json(route, moved && id === 68 ? { ...detailOf(68), state: 'waiting' } : detailOf(id)))
  await page.route('**/api/repos/alpha/lab/experiments/68/submit', (route) => { moved = true; return json(route, { ...detailOf(68), state: 'waiting' }) })
  await page.goto(rp('/lab/68'))
  await page.locator('#ask-approval').click()
  await expect(page.getByTestId('lab-review')).toBeVisible()
  await expect(page.getByTestId('lab-notice')).toHaveText('Moved to approval. Nothing is spent until you sign.')
  expect(posts).toEqual(['POST /api/repos/alpha/lab/experiments/68/submit'])
})

test('Approving takes two actions and the confirm box closes with Escape (R49, R84, R85)', async ({ page }) => {
  const posts = await withLab(page)
  await page.route('**/api/repos/alpha/lab/experiments/67/approve', (route) => json(route, { ...detailOf(67), state: 'running', locked_at: '2026-12-24T10:00:00+00:00', plan_hash: 'abc' }))
  await page.goto(rp('/lab/67'))
  await page.locator('#approve').click()
  await expect(page.getByTestId('lab-confirm')).toBeVisible()
  await expect(page.locator('#confirm-title')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('lab-confirm')).toHaveCount(0)
  await expect(page.locator('#approve')).toBeFocused()
  expect(posts).toEqual([])
  await page.locator('#approve').click()
  await page.locator('#confirm-approve').click()
  await expect(page.getByTestId('lab-notice')).toHaveText('Approved up to $26.00. The plan is locked.')
  expect(posts).toEqual(['POST /api/repos/alpha/lab/experiments/67/approve'])
})
