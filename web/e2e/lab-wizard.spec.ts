// The New experiment wizard (#1423, design #1408): the two flows that lead to it, its four states (empty, validation error, saving, error),
// the "Form cleared. Undo" notice and the interactions (Next, Back, Change, browser Back). The Lab API is answered from the page, so a
// draft is "saved" without writing or spending anything. Screenshots (the whole page; 360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts.
import { expect, test, type Page, type Route } from '@playwright/test'
import { labBlocks, labDetail, MANY } from '../src/features/lab/fixtures'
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
const QUESTION = 'Does low effort plan small tickets as well as medium effort?'

/** The draft the wizard opens for "Edit draft": complete, so the form opens on its last step. */
const draft = (id: number) => labDetail({
  id, state: 'draft', replicates: null, question: 'Is low effort enough for the Planner on small tickets?', budget_usd: 20, tickets: 20, looks: [10, 20], min_difference: 0.05,
  change: { field: 'planner_effort', a: 'high', b: 'low' }, main_measure: 'file_match',
  sides: { a: { model: 'claude-opus-5-6', effort: 'high' }, b: { model: 'claude-opus-5-6', effort: 'low' } },
})

/** The Lab answers from fixtures. `onPost` answers a POST of the list route (a new draft); `posts` collects every write. */
async function withLab(page: Page, onPost: (route: Route) => Promise<void> | void = (route) => json(route, draft(70), 201)) {
  await page.route('**/api/features', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    const real = (await (await route.fetch()).json()) as { toggles: { name: string; state: string }[] }
    await json(route, { ...real, toggles: real.toggles.map((t) => (t.name === TOGGLE ? { ...t, state: 'on' } : t)) })
  })
  const posts: string[] = []
  page.on('request', (r) => { if (r.method() !== 'GET' && new URL(r.url()).pathname.includes('/lab/')) posts.push(`${r.method()} ${new URL(r.url()).pathname}`) })
  await page.route('**/api/repos/alpha/lab/blocks', (route) => json(route, labBlocks())) // the catalog the sides step reads its choices from (#1460)
  await page.route(LIST, (route) => (route.request().method() === 'POST' ? onPost(route) : json(route, MANY)))
  await page.route(DETAIL, (route) => json(route, draft(Number(DETAIL.exec(new URL(route.request().url()).pathname)![1]))))
  return posts
}

const noSideways = (page: Page) => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
const step = (page: Page) => page.getByTestId('wizard-step-count')
const next = (page: Page) => page.getByRole('button', { name: 'Next' })

/** Fill the wizard up to the last step. The blank form needs only a question, the expectation and the two numbers. */
async function fillAll(page: Page) {
  await page.getByLabel('Your question').fill(QUESTION)
  await next(page).click()
  await page.getByLabel('B, the change').selectOption('low')
  await next(page).click()
  await page.getByLabel('What do you expect?').fill('Low effort names the right files as often as medium effort on small tickets.')
  await next(page).click()
  await page.getByLabel('Number of tickets').fill('20')
  await page.getByLabel('Most it may spend').fill('15')
}

test('Clicking New experiment on Experiment list opens New experiment form (R54, f1)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab'))
  await page.locator('#new-experiment').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab\/new(\?step=1)?$/)
  await expect(page.getByTestId('lab-new')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'New experiment' })).toBeVisible()
  await expect(step(page)).toHaveText('Step 1 of 4')
  await expect(page.getByTestId('lab-list-pane')).toBeVisible() // the list stays beside the form
})

test('Clicking Edit draft opens New experiment form, prefilled (R58, f5)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/68'))
  await page.locator('#edit-draft').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab\/new\?edit=68/)
  await expect(page.getByRole('heading', { name: 'Edit the draft of experiment 68' })).toBeVisible()
  await expect(step(page)).toHaveText('Step 4 of 4')
  await expect(page.getByLabel('Number of tickets')).toHaveValue('20')
  await expect(page.getByLabel('Most it may spend')).toHaveValue('20')
  await expect(page.getByTestId('wizard-summary-kind')).toHaveText('Is low effort enough for the Planner on small tickets?')
})

test('New experiment form · empty (R26, R107, R108)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/new'))
  await expect(page.getByLabel('Your question')).toBeVisible()
  // R108: two radio cards, the chosen one has the brand border
  const cards = page.locator('label:has(input[name="kind"])')
  await expect(cards).toHaveCount(2)
  const [chosen, other] = await Promise.all([cards.nth(0).evaluate((e) => getComputedStyle(e).borderColor), cards.nth(1).evaluate((e) => getComputedStyle(e).borderColor)])
  expect(chosen).not.toBe(other)
  // R107: the rail and the markers of the experiment timeline: the current step has the ring, the later ones are dashed
  await expect(page.locator('[data-marker="current"]')).toHaveCount(1)
  await expect(page.locator('[data-marker="next"]')).toHaveCount(3)
  expect(await page.locator('[data-marker="next"]').first().evaluate((m) => getComputedStyle(m).borderStyle)).toBe('dashed')
  await shoot(page, ['R26', 'R107', 'R108'], 'new-experiment-form', 'empty', async () => {
    await expect(page.getByLabel('Your question')).toBeVisible()
    await noSideways(page)
  })
})

test('New experiment form · validation error (R27, R109, R110)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/new'))
  await page.getByLabel('Your question').fill(QUESTION)
  await next(page).click()
  // R109: whether effort or model differs, A and B side by side, one select for what both sides share
  await expect(page.getByRole('radio', { name: 'The effort' })).toBeChecked()
  await page.getByLabel('B, the change').selectOption('medium')
  await next(page).click()
  const b = page.getByLabel('B, the change')
  await expect(b).toHaveAttribute('aria-invalid', 'true')
  await expect(b).toBeFocused() // focus goes to the first bad field
  await expect(page.getByRole('alert')).toHaveText('One answer needs a change.')
  await expect(page.locator('#e-b')).toContainText('A and B are the same, so there is nothing to compare.')
  // R110: a red bordered summary, a red field border and red text under the field
  const red = await page.locator('#form-problem').evaluate((e) => getComputedStyle(e).borderColor)
  expect(await b.evaluate((e) => getComputedStyle(e).borderColor)).toBe(red)
  expect(await page.locator('#e-b').evaluate((e) => getComputedStyle(e).color)).toBe(red)
  await shoot(page, ['R27', 'R109', 'R110'], 'new-experiment-form', 'validation-error', async () => {
    await expect(page.locator('#e-b')).toBeVisible()
    await noSideways(page)
  })
})

test('New experiment form · saving (R28, R111)', async ({ page }) => {
  let release: () => void = () => {}
  const held = new Promise<void>((resolve) => { release = resolve })
  const posts = await withLab(page, async (route) => { await held; await json(route, draft(70), 201) })
  await page.goto(rp('/lab/new'))
  await fillAll(page)
  await page.getByRole('button', { name: 'Save draft' }).click()
  const saving = page.getByRole('button', { name: /Saving draft/ })
  await expect(saving).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Back' })).toBeDisabled()
  await expect(page.getByLabel('Number of tickets')).toBeDisabled()
  expect(posts).toEqual(['POST /api/repos/alpha/lab/experiments']) // one request, nothing else written
  await shoot(page, ['R28', 'R111'], 'new-experiment-form', 'saving', async () => {
    await expect(saving).toBeVisible()
    await noSideways(page)
  })
  release()
  await expect(page).toHaveURL(/\/lab\/70$/)
})

test('New experiment form · error, then Try again opens the draft (R29)', async ({ page }) => {
  let fail = true
  const posts = await withLab(page, (route) => (fail ? json(route, { detail: 'error: the database is busy' }, 500) : json(route, draft(70), 201)))
  await page.goto(rp('/lab/new'))
  await fillAll(page)
  await page.getByRole('button', { name: 'Save draft' }).click()
  const box = page.getByTestId('lab-error')
  await expect(box).toContainText('The draft was not saved.')
  await expect(box).toContainText('Everything you wrote is still here. Try to save again.')
  await expect(box).toContainText('error: the database is busy')
  await expect(page.getByLabel('Number of tickets')).toHaveValue('20') // everything typed is kept
  await expect(page.getByLabel('Most it may spend')).toHaveValue('15')
  await expect(page.getByTestId('wizard-summary-kind')).toHaveText(QUESTION)
  await shoot(page, 'R29', 'new-experiment-form', 'error', async () => {
    await expect(box).toBeVisible()
    await noSideways(page)
  })
  fail = false
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page).toHaveURL(/\/lab\/70$/)
  expect(posts).toEqual(['POST /api/repos/alpha/lab/experiments', 'POST /api/repos/alpha/lab/experiments'])
})

test('Start over, then typing removes "Form cleared. Undo" and the focus stays in the field (R64)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/new'))
  await page.getByLabel('Your question').fill(QUESTION)
  await next(page).click()
  await expect(step(page)).toHaveText('Step 2 of 4')
  await page.goto(rp('/lab'))
  await page.locator('#new-experiment').click()
  await expect(page.getByText('What you typed before is still here.')).toBeVisible()
  await expect(step(page)).toHaveText('Step 2 of 4')
  await page.getByRole('button', { name: 'Start over' }).click()
  await expect(page.getByText('Form cleared.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Undo' })).toBeFocused()
  const field = page.getByLabel('Your question')
  await expect(field).toHaveValue('')
  await field.click()
  await page.keyboard.type('Is it new?')
  await expect(page.getByText('Form cleared.')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Undo' })).toHaveCount(0)
  await expect(field).toBeFocused()
  await expect(field).toHaveValue('Is it new?')
  await shoot(page, 'R64', 'new-experiment-form', 'form-cleared', async () => {
    await expect(field).toBeVisible()
    await noSideways(page)
  })
})

test('Next validates the step and opens the next one (R112)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/new'))
  await next(page).click()
  await expect(step(page)).toHaveText('Step 1 of 4') // an empty question stops it
  await expect(page.getByLabel('Your question')).toBeFocused()
  await page.getByLabel('Your question').fill('Is it so.')
  await next(page).click()
  await expect(page.getByLabel('Your question')).toHaveAccessibleDescription(/End the question with a question mark\./)
  await page.getByLabel('Your question').fill(QUESTION)
  await next(page).click()
  await expect(step(page)).toHaveText('Step 2 of 4')
  await expect(page.getByTestId('wizard-summary-kind')).toHaveText(QUESTION)
  await expect(page).toHaveURL(/step=2/)
})

test('Back and Change return to earlier steps with the answers kept (R113)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/new'))
  await fillAll(page)
  await page.getByRole('button', { name: 'Back' }).click()
  await expect(step(page)).toHaveText('Step 3 of 4')
  await expect(page.getByLabel('What do you expect?')).toHaveValue(/Low effort names the right files/)
  await page.getByRole('button', { name: 'Change: Two sides' }).click()
  await expect(step(page)).toHaveText('Step 2 of 4')
  await expect(page.getByLabel('B, the change')).toHaveValue('low')
  await page.getByRole('button', { name: 'Change: Question' }).click()
  await expect(step(page)).toHaveText('Step 1 of 4')
  await expect(page.getByLabel('Your question')).toHaveValue(QUESTION)
  await next(page).click()
  await next(page).click()
  await next(page).click()
  await expect(page.getByLabel('Number of tickets')).toHaveValue('20') // the later steps kept theirs too
  await expect(page.getByLabel('Most it may spend')).toHaveValue('15')
})

test('Browser Back moves one step, also after coming back to kept text (R114)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/new'))
  await page.getByLabel('Your question').fill(QUESTION)
  await next(page).click()
  await next(page).click()
  await expect(step(page)).toHaveText('Step 3 of 4')
  await page.goBack()
  await expect(step(page)).toHaveText('Step 2 of 4')
  await page.goBack()
  await expect(step(page)).toHaveText('Step 1 of 4')
  await page.goForward()
  await expect(step(page)).toHaveText('Step 2 of 4')
  // leave to the list and come back: the step the owner left, and Back still goes one step
  await page.goto(rp('/lab'))
  await page.locator('#new-experiment').click()
  await expect(page.getByText('What you typed before is still here.')).toBeVisible()
  await expect(step(page)).toHaveText('Step 2 of 4')
  await page.goBack()
  await expect(step(page)).toHaveText('Step 1 of 4')
  await expect(page.getByLabel('Your question')).toHaveValue(QUESTION)
})
