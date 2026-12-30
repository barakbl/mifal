// The running experiment (#1420, design #1408): progress, the five reasons to wait, the pause, the stop box and the error. The Lab API
// is answered from the page, so each state is exact and nothing is paid. Screenshots (the whole page; 360 and desktop, light and dark)
// go to $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts.
import { expect, test, type Page, type Route } from '@playwright/test'
import { labDetail, MANY } from '../src/features/lab/fixtures'
import type { LabExperimentDetail, LabListItem } from '../src/lib/api/types'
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
const noSideways = (page: Page) => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
/** A computed colour (the app uses oklch) as [r, g, b], read back from a canvas pixel. */
const rgb = (css: string, page: Page) => page.evaluate((c) => {
  const cv = document.createElement('canvas'); cv.width = cv.height = 1
  const ctx = cv.getContext('2d')!
  ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1)
  return Array.from(ctx.getImageData(0, 0, 1, 1).data.slice(0, 3))
}, css)
const pane = (page: Page) => page.getByTestId('lab-pane')

const PROGRESS = { tickets: 20, counted: 7, left_out: 1, to_come: 12 }
const BUDGET = { limit_usd: 36, spent_usd: 10.72, held_usd: 0, left_usd: 25.28 }

/** Experiment 66 of the list fixture, running: 7 of 20 done, one left out, $10.72 of $36. `over` makes it wait or pause. */
function live(over: Partial<LabExperimentDetail> = {}): LabExperimentDetail {
  const r = MANY.items.find((e) => e.id === 66)!
  return labDetail({
    id: 66, question: r.question, updated: r.updated, state: 'running', replicates: null, locked_at: '2026-12-23T09:30:00+00:00', created: '2026-12-21T09:30:00+00:00',
    budget_usd: 36, tickets: 20, budget: BUDGET, progress: PROGRESS, estimate: null, ...over,
  })
}

/** The list with row 66 as the detail says it is (the chip and the row's second line come from there). */
function listOf(e: LabExperimentDetail) {
  const { id, state, pause_code, pause_reason, progress, budget_usd } = e
  return { ...MANY, items: MANY.items.map((x): LabListItem => (x.id === id ? { ...x, state, pause_code, pause_reason, progress, budget_usd, spent_usd: e.budget?.spent_usd ?? 0 } : x)) }
}

interface Lab { posts: string[]; requests: string[] }

/** The Lab answers from fixtures. `posts` collects every request that writes, `requests` every request to the Lab. */
async function withLab(page: Page, e: LabExperimentDetail = live(), detail: (route: Route, id: number) => Promise<void> | void = (route) => json(route, e)): Promise<Lab> {
  await page.route('**/api/features', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    const real = (await (await route.fetch()).json()) as { toggles: { name: string; state: string }[] }
    await json(route, { ...real, toggles: real.toggles.map((t) => (t.name === TOGGLE ? { ...t, state: 'on' } : t)) })
  })
  const lab: Lab = { posts: [], requests: [] }
  page.on('request', (r) => {
    const u = new URL(r.url())
    if (!u.pathname.includes('/api/repos/alpha/lab/')) return
    lab.requests.push(`${r.method()} ${u.pathname}`)
    if (r.method() !== 'GET') lab.posts.push(`${r.method()} ${u.pathname}`)
  })
  await page.route(LIST, (route) => json(route, listOf(e)))
  await page.route(DETAIL, (route) => detail(route, Number(DETAIL.exec(new URL(route.request().url()).pathname)![1])))
  return lab
}

const squares = (page: Page, kind: string) => page.getByTestId('lab-squares').locator(`[data-square="${kind}"]`)

test('Experiment running · running (R11, R36, R86, R87, R90, R92)', async ({ page }) => {
  await withLab(page)
  await page.goto(rp('/lab/66'))
  const run = page.getByTestId('lab-run')
  await expect(page.getByTestId('lab-run-count')).toHaveText('7 of 20 tickets done')
  await expect(pane(page).getByTestId('lab-chip')).toHaveText('Running')
  expect(await page.getByTestId('lab-timeline').locator('[data-step]').evaluateAll((els) => els.map((e) => e.getAttribute('data-kind')))).toEqual(['done', 'done', 'done', 'current', 'next'])
  await expect(page.getByTestId('lab-summary-plan')).toHaveText('High effort against medium effort, 20 tickets')
  await expect(page.getByTestId('lab-summary-approval')).toHaveText('Signed by you, up to $36.00')
  await expect(page.locator('[data-step="plan"] button')).toContainText('23 Dec 2026')
  // R36 and R86: one square each, in the order done, left out, still to come
  await expect(squares(page, 'done')).toHaveCount(7)
  await expect(squares(page, 'out')).toHaveCount(1)
  await expect(squares(page, 'later')).toHaveCount(12)
  await expect(run).toContainText('7 done')
  await expect(run).toContainText('1 left out')
  await expect(run).toContainText('12 still to come')
  await expect(run).toContainText('A ticket is left out when one side gave no plan. It counts for neither side.')
  const look = (kind: string) => squares(page, kind).first().evaluate((s) => { const c = getComputedStyle(s); return { bg: c.backgroundColor, image: c.backgroundImage, border: c.borderTopColor } })
  const [done, out, later] = [await look('done'), await look('out'), await look('later')]
  expect(done.bg).not.toBe(later.bg) // filled against an empty outline
  expect(out.image).toContain('linear-gradient') // the diagonal line
  expect(later.image).toBe('none')
  // R87: a thin dark fill on a muted track, the amount in bold on the left, "at most" on the right
  const spend = page.getByTestId('lab-spend')
  await expect(spend.locator('strong')).toHaveText('$10.72')
  await expect(spend).toContainText('at most $36.00')
  const bar = spend.getByRole('progressbar')
  const [track, fill] = [await bar.boundingBox(), await bar.locator('div').boundingBox()]
  expect(track!.height).toBeLessThanOrEqual(8)
  expect(fill!.width / track!.width).toBeCloseTo(10.72 / 36, 1)
  expect(await bar.evaluate((b) => getComputedStyle(b).backgroundColor)).not.toBe(await bar.locator('div').evaluate((d) => getComputedStyle(d).backgroundColor))
  // R90: an outline button with red text
  const stop = page.getByRole('button', { name: 'Stop experiment' })
  const style = await stop.evaluate((b) => { const c = getComputedStyle(b); return { color: c.color, bg: c.backgroundColor, border: c.borderTopWidth } })
  expect(style.border).toBe('1px')
  const [r, g, b] = await rgb(style.color, page)
  expect(r).toBeGreaterThan(g + 40) // red, not the body's dark text
  expect(r).toBeGreaterThan(b + 40)
  // R92: the Verdict stays a closed future step
  await expect(page.getByTestId('lab-summary-verdict')).toHaveText('Opens when the experiment ends. Until then the result and the plans stay closed, so a lucky start cannot mislead anyone.')
  await expect(page.locator('[data-step="verdict"]')).toHaveAttribute('data-kind', 'next')
  await expect(page.getByTestId('lab-pause')).toHaveCount(0)
  await shoot(page, ['R11', 'R36', 'R86', 'R87', 'R90', 'R92'], 'experiment-running', 'running', async () => {
    await expect(page.getByTestId('lab-run-count')).toBeVisible()
    await noSideways(page)
  })
})

const WAITS = [
  { state: 'waiting', code: 'usage_limit', reason: 'the Claude usage limit is in effect until 17:00', title: 'Waiting for the usage limit', sentence: 'The Claude usage limit is in effect until 17:00. The experiment goes on by itself after that.' },
  { state: 'waiting-ticket', code: 'ticket', reason: 'ticket #12 is running', title: 'Waiting for a ticket', sentence: 'Ticket #12 is running. Your tickets go first, and the experiment goes on by itself after that.' },
  { state: 'waiting-hours', code: 'hours', reason: "it is outside the Lab's hours (22:00-06:00)", title: "Waiting for the Lab's hours", sentence: "It is outside the Lab's hours (22:00-06:00). It goes on by itself when they start." },
  { state: 'waiting-experiment', code: 'experiment', reason: 'experiment 12 was approved first and has the Lab', title: 'Waiting for another experiment', sentence: 'Experiment 12 was approved first and has the Lab. Only one experiment runs at a time, so this one goes on when the Lab is free.' },
] as const

for (const w of WAITS) {
  test(`Experiment running · ${w.state.replace('-', ' ')} (R12, R88, R89)`, async ({ page }) => {
    await withLab(page, live({ state: 'paused', pause_code: w.code, pause_reason: w.reason }))
    await page.goto(rp('/lab/66'))
    const box = page.getByTestId('lab-pause')
    await expect(box).toContainText(w.title)
    await expect(box).toContainText(w.sentence)
    await expect(box).toContainText('You do not have to do anything.')
    await expect(box.getByRole('button')).toHaveCount(0)
    expect(await box.evaluate((b) => getComputedStyle(b).borderTopStyle)).toBe('dashed') // R88
    // the box comes first in the Run step, then the progress
    const [boxTop, countTop] = [(await box.boundingBox())!.y, (await page.getByTestId('lab-run-count').boundingBox())!.y]
    expect(boxTop).toBeLessThan(countTop)
    // R89: "On hold" with a dashed outline, and the list row names the reason
    const chip = pane(page).getByTestId('lab-chip')
    await expect(chip).toHaveText('On hold')
    expect(await chip.evaluate((c) => getComputedStyle(c).borderTopStyle)).toBe('dashed')
    await expect(page.locator('#experiment-66')).toContainText(w.title)
    await shoot(page, ['R12', 'R88', 'R89'], 'experiment-running', w.state, async () => {
      await expect(box).toBeVisible()
      await noSideways(page)
    })
  })
}

test('Experiment running · paused (R13)', async ({ page }) => {
  await withLab(page, live({ state: 'paused', pause_code: 'no_runner', pause_reason: 'no runner exists for a trial on the planner step' }))
  await page.goto(rp('/lab/66'))
  const box = page.getByTestId('lab-pause')
  await expect(box).toContainText('Paused, mifal cannot run this kind of experiment yet')
  await expect(box).toContainText('This version of mifal has no way to run it. Update mifal, or stop the experiment.')
  await expect(box).not.toContainText('do not have to do anything')
  await expect(pane(page).getByTestId('lab-chip')).toHaveText('Paused')
  await expect(page.locator('#experiment-66')).toContainText('Paused, mifal cannot run this kind of experiment yet')
  await expect(page.getByTestId('lab-run-count')).toHaveText('7 of 20 tickets done')
  await shoot(page, 'R13', 'experiment-running', 'paused', async () => {
    await expect(box).toBeVisible()
    await noSideways(page)
  })
})

test('Experiment running · paused, budget: a new version with a larger budget opens the form at Size and limit (R65)', async ({ page }) => {
  const paused = live({ state: 'paused', pause_code: 'budget', pause_reason: 'the budget is not enough (mifal lab new --replicates 3)', budget: { limit_usd: 36, spent_usd: 30.1, held_usd: 3, left_usd: 2.9 }, jobs: { items: [{ status: 'open', max_usd: 5.5 }] } })
  const draft = labDetail({
    id: 70, state: 'draft', previous_id: 66, replicates: null, question: paused.question, budget_usd: 36, tickets: 20, looks: [10, 20], min_difference: 0.05,
    background: 'Known.', h1: 'High effort names more files.', change: { field: 'planner_effort', a: 'medium', b: 'high' }, missing: [], estimate: null,
  })
  const lab = await withLab(page, paused, (route, id) => json(route, id === 70 ? draft : paused))
  await page.route('**/api/repos/alpha/lab/experiments/66/new-version', (route) => json(route, draft, 201))
  await page.goto(rp('/lab/66'))
  const box = page.getByTestId('lab-pause')
  await expect(box).toContainText('Paused, the budget is not enough')
  await expect(box).toContainText("This experiment's own budget is not enough: $33.10 of $36.00 is used, and the next plan may cost up to $5.50.")
  await expect(box).toContainText('Stop it, or make a new version with a larger budget. A new version starts from the beginning.')
  await expect(box).not.toContainText('do not have to do anything')
  await expect(box).not.toContainText('mifal lab')
  await expect(box).not.toContainText('daily')
  await shoot(page, 'R65', 'experiment-running', 'paused-budget', async () => {
    await expect(box.getByRole('button', { name: 'New version with a larger budget' })).toBeVisible()
    await noSideways(page)
  })
  await page.setViewportSize({ width: 1280, height: 860 })
  await box.getByRole('button', { name: 'New version with a larger budget' }).click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab\/new\?edit=70/)
  await expect(page.locator('#form-step')).toHaveText('Size and limit')
  expect(lab.posts).toEqual(['POST /api/repos/alpha/lab/experiments/66/new-version']) // one draft, no approve, no stop
})

test('Experiment running · stop confirmation with reason (R14, R91)', async ({ page }) => {
  const lab = await withLab(page)
  await page.goto(rp('/lab/66'))
  await page.getByRole('button', { name: 'Stop experiment' }).click()
  const box = page.getByTestId('lab-stop-box')
  await expect(box.getByRole('heading', { name: 'Stop experiment 66?' })).toBeFocused()
  await expect(box).toContainText('The $10.72 already spent stays spent. There will be no verdict, and it cannot go on later.')
  await expect(box.getByText('Why do you stop it?')).toBeVisible()
  await expect(box).toContainText('Kept with the experiment, so you know it later.')
  const solid = box.getByRole('button', { name: 'Stop the experiment' })
  await expect(box.getByRole('button', { name: 'Keep it running' })).toBeVisible()
  const bg = await solid.evaluate((b) => getComputedStyle(b).backgroundColor)
  const [r, g] = await rgb(bg, page)
  expect(r).toBeGreaterThan(g + 60) // solid red
  expect(lab.posts).toEqual([])
  await shoot(page, ['R14', 'R91'], 'experiment-running', 'stop-confirmation-with-reason', async () => {
    await expect(box).toBeVisible()
    await noSideways(page)
  })
})

test('Stopping: the box replaces the button, Escape and Keep it running close it, an empty reason is refused (R50, R93, R94, R95)', async ({ page }) => {
  const lab = await withLab(page)
  await page.route('**/api/repos/alpha/lab/experiments/66/stop', (route) => json(route, { ...live(), state: 'stopped', stop_reason: route.request().postDataJSON().reason, progress: PROGRESS }))
  await page.goto(rp('/lab/66'))
  const open = page.getByRole('button', { name: 'Stop experiment' })
  await open.click() // R93
  await expect(page.getByTestId('lab-stop-box')).toBeVisible()
  await expect(open).toHaveCount(0)
  await page.keyboard.press('Escape') // R94
  await expect(page.getByTestId('lab-stop-box')).toHaveCount(0)
  await expect(open).toBeFocused()
  await open.click()
  await page.getByRole('button', { name: 'Keep it running' }).click() // R94
  await expect(page.getByTestId('lab-stop-box')).toHaveCount(0)
  await open.click()
  await page.getByRole('button', { name: 'Stop the experiment' }).click() // R50, R95
  await expect(page.getByTestId('lab-stop-reason-error')).toHaveText('Write why you stop it.')
  await expect(page.getByLabel('Why do you stop it?')).toBeFocused()
  expect(lab.posts).toEqual([])
  await page.getByLabel('Why do you stop it?').fill('the sides were wrong')
  await page.getByRole('button', { name: 'Stop the experiment' }).click()
  await expect(page.getByTestId('lab-notice')).toHaveText('Experiment stopped. There is no verdict.')
  expect(lab.posts).toEqual(['POST /api/repos/alpha/lab/experiments/66/stop'])
})

test('Experiment running · error (R15)', async ({ page }) => {
  let fail = true
  await withLab(page, live(), (route) => (fail ? json(route, { detail: 'error: the Lab did not answer within 10 seconds' }, 500) : json(route, live())))
  await page.goto(rp('/lab/66'))
  const box = page.getByTestId('lab-error')
  await expect(box).toBeVisible({ timeout: 20_000 })
  await expect(box).toContainText('The progress could not be loaded.')
  await expect(box).toContainText('The experiment itself goes on. Try again to see how far it is.')
  await expect(box).toContainText('error: the Lab did not answer within 10 seconds')
  await expect(page.getByRole('button', { name: 'Stop experiment' })).toHaveCount(0) // nothing is known to stop on
  expect(await page.getByTestId('lab-timeline').locator('[data-step]').evaluateAll((els) => els.map((e) => e.getAttribute('data-kind')))).toEqual(['done', 'done', 'done', 'current', 'next'])
  await expect(page.getByTestId('lab-summary-approval')).toHaveText('Signed by you, up to $36.00')
  await shoot(page, 'R15', 'experiment-running', 'error', async () => {
    await expect(box).toBeVisible()
    await noSideways(page)
  })
  fail = false
  await box.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByTestId('lab-run-count')).toHaveText('7 of 20 tickets done')
})

test('While it runs, neither the page nor its requests carry a result or a plan (R43)', async ({ page }) => {
  const lab = await withLab(page)
  await page.goto(rp('/lab/66'))
  await expect(page.getByTestId('lab-run-count')).toBeVisible()
  await page.getByRole('button', { name: 'Plan' }).click() // opening a step asks for nothing more
  await expect(page.getByTestId('lab-run')).toBeVisible()
  const lists = lab.requests.filter((r) => r === 'GET /api/repos/alpha/lab/experiments')
  const details = lab.requests.filter((r) => r === 'GET /api/repos/alpha/lab/experiments/66')
  expect(lists.length).toBeGreaterThan(0)
  expect(details.length).toBeGreaterThan(0)
  expect([...new Set(lab.requests)].sort()).toEqual(['GET /api/repos/alpha/lab/experiments', 'GET /api/repos/alpha/lab/experiments/66']) // never a write, never /tickets/
  await expect(page.getByTestId('lab-summary-verdict')).toContainText('the result and the plans stay closed')
  await expect(page.getByRole('link', { name: /result|plans of/i })).toHaveCount(0)
})

test('Sixty tickets wrap to more rows and nothing scrolls sideways at 360 (R36)', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 })
  await withLab(page, live({ tickets: 60, progress: { tickets: 60, counted: 20, left_out: 2, to_come: 38 } }))
  await page.goto(rp('/lab/66'))
  await expect(page.getByTestId('lab-run-count')).toHaveText('20 of 60 tickets done')
  await expect(page.getByTestId('lab-squares').locator('[data-square]')).toHaveCount(60)
  await noSideways(page)
  const rows = await page.getByTestId('lab-squares').locator('[data-square]').evaluateAll((els) => new Set(els.map((e) => Math.round(e.getBoundingClientRect().top))).size)
  expect(rows).toBeGreaterThan(2)
})

test('A budget pause at the largest budget has no larger-budget button: it can only be stopped', async ({ page }) => {
  await withLab(page, live({ state: 'paused', pause_code: 'budget', pause_reason: 'x', budget_usd: 100, budget: { limit_usd: 100, spent_usd: 96, held_usd: 0, left_usd: 4 } }))
  await page.goto(rp('/lab/66'))
  await expect(page.getByTestId('lab-pause')).toContainText('so it can only be stopped')
  await expect(page.getByRole('button', { name: /larger budget/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Stop experiment' })).toBeVisible()
})

