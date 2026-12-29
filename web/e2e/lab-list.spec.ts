// The Lab page shell and experiment list (#1418, design #1408): the five states, the flows that lead into it and out of it, and the
// list's own interactions. The Lab API is answered from the page, so each state is exact and nothing is paid; the toggle is read from
// the real /api/features and only its state is changed. Screenshots (the whole page; 360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts.
import { expect, test, type Page, type Route } from '@playwright/test'
import { EMPTY, MANY } from '../src/features/lab/fixtures'
import { headerReady, navEntry, rp } from './helpers'
import { shoot } from './spec-shots'

// a route handler that calls route.fetch() must not outlive the test ("route.fetch: Test ended")
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json

const TOGGLE = 'mifal-1384-lab'
const LIST = '**/api/repos/alpha/lab/experiments'
const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body })

/** The toggles as the server has them, with the Lab on or off. */
async function lab(page: Page, on: boolean) {
  await page.route('**/api/features', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    const real = (await (await route.fetch()).json()) as { toggles: { name: string; state: string }[] }
    await json(route, { ...real, toggles: real.toggles.map((t) => (t.name === TOGGLE ? { ...t, state: on ? 'on' : 'off' } : t)) })
  })
}

/** Every request the page makes to the Lab API. */
function labRequests(page: Page): string[] {
  const seen: string[] = []
  page.on('request', (r) => { if (new URL(r.url()).pathname.startsWith('/api/') && new URL(r.url()).pathname.includes('/lab')) seen.push(`${r.method()} ${new URL(r.url()).pathname}`) })
  return seen
}

async function withList(page: Page, body: unknown = MANY) {
  await lab(page, true)
  await page.route(LIST, (route) => json(route, body))
}

const noSideways = (page: Page) => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)

test('Experiment list · loading (R1, R70)', async ({ page }) => {
  await lab(page, true)
  let release: () => void = () => {}
  const gate = new Promise<void>((resolve) => { release = resolve })
  await page.route(LIST, async (route) => { await gate; await json(route, MANY) })
  await page.goto(rp('/lab'))
  const bones = page.getByTestId('lab-loading')
  await expect(bones).toBeVisible()
  // six rows of two bones; no chance sentence yet; the verdict guide stays on a wide screen
  await expect(bones.locator('[data-slot="skeleton"]')).toHaveCount(12)
  await expect(page.getByTestId('lab-chance')).toHaveCount(0)
  await shoot(page, ['R1', 'R70'], 'experiment-list', 'loading', async () => {
    await expect(bones).toBeVisible()
    await noSideways(page)
  })
  release()
  await expect(page.getByTestId('lab-chance')).toBeVisible()
})

test('Experiment list · empty (R2, R72)', async ({ page }) => {
  await withList(page, EMPTY)
  await page.goto(rp('/lab'))
  const empty = page.getByTestId('lab-empty')
  await expect(empty.getByRole('heading', { name: 'No experiments yet' })).toBeVisible()
  await expect(page.locator('#new-experiment')).toHaveCount(0) // no header button
  await expect(empty.getByRole('link')).toHaveCount(1)
  await shoot(page, ['R2', 'R72'], 'experiment-list', 'empty', async () => {
    await expect(empty).toBeVisible()
    await noSideways(page)
  })
})

test('Experiment list · error (R3, R71)', async ({ page }) => {
  await lab(page, true)
  let fail = true
  await page.route(LIST, (route) => (fail ? json(route, { detail: 'error: the Lab did not answer within 10 seconds' }, 500) : json(route, MANY)))
  await page.goto(rp('/lab'))
  const box = page.getByTestId('lab-error')
  await expect(box).toBeVisible({ timeout: 20_000 })
  await expect(box).toContainText('The experiments could not be loaded.')
  await expect(box).toContainText('error: the Lab did not answer within 10 seconds')
  await expect(page.getByTestId('lab-list-pane').getByTestId('lab-error')).toBeVisible() // inside the list pane
  await shoot(page, ['R3', 'R71'], 'experiment-list', 'error', async () => {
    await expect(box).toBeVisible()
    await noSideways(page)
  })
  fail = false
  await box.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByTestId('lab-group-waits')).toBeVisible()
})

test('Experiment list · many items (R4, R35, R39, R66, R68, R69)', async ({ page }) => {
  await withList(page)
  await page.goto(rp('/lab'))
  const groups = page.getByTestId('lab-list-pane')
  // R39: the sentence is the server's chance_text, as it is
  await expect(page.getByTestId('lab-chance')).toContainText(MANY.count.chance_text)
  // the groups, each with its count
  for (const [key, title, n] of [['waits', 'Waits for you', 2], ['running', 'Running now', 1], ['drafts', 'Drafts', 2], ['ended', 'Ended', 64]] as const) {
    await expect(page.getByTestId(`lab-group-${key}`).getByRole('heading', { name: `${title} ${n}` })).toBeVisible()
  }
  // R35: number, state chip, date, question, status line and cost against budget
  const row = page.locator('#experiment-65')
  await expect(row).toContainText('65')
  await expect(row.getByTestId('lab-chip')).toHaveText('Ended')
  await expect(row).toContainText('22 Dec 2026')
  await expect(row).toContainText('Does Sonnet 5.6 name the right files more often than Haiku 5.5?')
  await expect(row).toContainText('Clear difference. Needs your decision')
  await expect(row).toContainText('$9.84 of $14.00')
  await expect(page.locator('#experiment-66')).toContainText('7 of 20 tickets done')
  await expect(page.locator('#experiment-67')).toContainText('Needs your approval')
  await expect(page.locator('#experiment-67')).toContainText('up to $26.00')
  await expect(page.locator('#experiment-69')).toContainText('no limit set yet')
  // R66: flat rows split by 1px lines, not cards
  const rowStyle = await page.locator('#experiment-65').evaluate((a) => {
    const li = getComputedStyle(a.parentElement!)
    return { bottom: li.borderBottomWidth, radius: li.borderRadius, shadow: li.boxShadow }
  })
  expect(rowStyle).toEqual({ bottom: '1px', radius: '0px', shadow: 'none' })
  // R68: the chips
  const chip = (id: number) => page.locator(`#experiment-${id}`).getByTestId('lab-chip')
  await expect(chip(67)).toHaveAttribute('data-kind', 'solid')
  await expect(chip(66)).toHaveAttribute('data-kind', 'tint')
  await expect(chip(69)).toHaveAttribute('data-kind', 'dashed')
  await expect(chip(65)).toHaveAttribute('data-kind', 'plain')
  expect(await chip(69).evaluate((c) => getComputedStyle(c).borderStyle)).toBe('dashed')
  expect(await chip(65).evaluate((c) => getComputedStyle(c).borderStyle)).toBe('solid')
  expect(await chip(67).evaluate((c) => getComputedStyle(c).backgroundColor)).not.toBe('rgba(0, 0, 0, 0)')
  // R69: a long question is cut after three lines
  const clamp = await page.locator('#experiment-69 .line-clamp-3').evaluate((q) => ({ lines: getComputedStyle(q).webkitLineClamp, cut: q.scrollHeight > q.clientHeight }))
  expect(clamp).toEqual({ lines: '3', cut: true })
  // the Ended group shows 20 rows and a button for the rest
  await expect(page.getByTestId('lab-group-ended').locator('li')).toHaveCount(20)
  await expect(groups.getByTestId('show-more-ended')).toHaveText('Show 20 more of 44')
  await shoot(page, ['R4', 'R35', 'R39', 'R66', 'R68', 'R69'], 'experiment-list', 'many-items', async () => {
    await expect(groups.getByTestId('lab-group-ended')).toBeVisible()
    await noSideways(page)
  })
})

test('Experiment list · the selected row has a light tint (R67)', async ({ page }) => {
  await withList(page)
  await page.goto(rp('/lab/67'))
  const row = page.locator('#experiment-67')
  await expect(row).toHaveAttribute('aria-current', 'page')
  // not the page's own colour: a tint of the accent, and a quiet one
  const [bg, plain] = await Promise.all([row.evaluate((a) => getComputedStyle(a).backgroundColor), page.locator('#experiment-65').evaluate((a) => getComputedStyle(a).backgroundColor)])
  expect(bg).not.toBe(plain)
  await shoot(page, 'R67', 'experiment-list', 'row-selected', async () => {
    await expect(page.getByTestId('lab-pane')).toBeVisible()
    await noSideways(page)
  })
})

test('Experiment list · toggle off (R5, R42, R73)', async ({ page }) => {
  await lab(page, false)
  const seen = labRequests(page)
  await page.goto(rp('/lab'))
  const off = page.getByTestId('lab-off')
  await expect(off.getByRole('heading', { name: 'The Lab is turned off' })).toBeVisible()
  await expect(off.getByRole('heading', { name: 'To turn it on' })).toBeVisible()
  await expect(off.locator('ol > li')).toHaveCount(3)
  await expect(off.getByRole('link', { name: 'Toggles' })).toHaveAttribute('href', '/toggles')
  await expect(off).toContainText(TOGGLE)
  // no two panes, no menu entry, no Lab request
  await expect(page.getByTestId('lab-list-pane')).toHaveCount(0)
  await expect(page.locator('a[data-action="open-lab"]')).toHaveCount(0)
  await expect(page.getByTestId('nav-lab')).toHaveCount(0)
  expect(seen).toEqual([])
  await shoot(page, ['R5', 'R73'], 'experiment-list', 'toggle-off', async () => {
    await expect(off).toBeVisible()
    await noSideways(page)
  })
  expect(seen).toEqual([])
})

// -- flows ---------------------------------------------------------------------------------------------------------

test('Write the first draft opens New experiment (R55)', async ({ page }) => {
  await withList(page, EMPTY)
  await page.goto(rp('/lab'))
  await page.locator('#first-experiment').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab\/new(\?step=\d)?$/)
  await expect(page.getByTestId('lab-new').getByRole('heading', { name: 'New experiment' })).toBeVisible()
})

test('Clicking back returns to the Experiment list (R57, R76)', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 })
  await withList(page)
  await page.goto(rp('/lab'))
  await page.locator('#experiment-66').click() // a phone: the page replaces the list
  await expect(page).toHaveURL(/\/lab\/66$/)
  await expect(page.getByTestId('lab-list-pane')).toBeHidden()
  await expect(page.getByTestId('lab-pane').getByRole('heading', { name: 'Does Fable 5.2 name the right files more often than Opus 5.6?' })).toBeFocused()
  await page.locator('#back-to-list').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab$/)
  await expect(page.getByTestId('lab-list-pane')).toBeVisible()
  await expect(page.locator('#experiment-66')).toBeFocused() // focus returns to the row that was opened
  // the new-experiment page has the same way back
  await page.locator('#new-experiment').click()
  await expect(page).toHaveURL(/\/lab\/new(\?step=\d)?$/)
  await page.locator('#back-to-list').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab$/)
})

test('Back on a phone returns to the row far down the list, in view (R76)', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 })
  await withList(page)
  await page.goto(rp('/lab'))
  const ended = page.getByTestId('lab-group-ended')
  await ended.getByRole('button', { name: 'Show 20 more of 44' }).click()
  const row = ended.getByRole('listitem').last().getByRole('link')
  await row.scrollIntoViewIfNeeded()
  const id = await row.getAttribute('id')
  expect(id).toMatch(/^experiment-\d+$/)
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(1000) // settled low in the list
  await row.click()
  await expect(page).toHaveURL(/\/lab\/\d+$/)
  await expect(page.getByTestId('lab-list-pane')).toBeHidden()
  await page.locator('#back-to-list').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab$/)
  await expect(page.locator(`#${id}`)).toBeFocused()
  await expect(page.locator(`#${id}`)).toBeInViewport() // the position came back with the focus
})

test('The browser Back button also gives the focus back to the row (R76)', async ({ page }) => {
  await withList(page)
  await page.goto(rp('/lab'))
  await page.locator('#experiment-65').click()
  await expect(page).toHaveURL(/\/lab\/65$/)
  await page.goBack()
  await expect(page).toHaveURL(/\/r\/alpha\/lab$/)
  await expect(page.locator('#experiment-65')).toBeFocused()
})

test('Clicking Lab opens the Experiment list (R59)', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 860 }) // a width where Lab is always in More, whatever else the header shows
  await withList(page)
  await page.goto(rp('/ideas'))
  // the header mounts again once the toggles and the repo list are in: the logo is the Inbox link only with the Lab on
  await expect(page.locator('header a[data-action="home"]')).toBeVisible()
  await headerReady(page)
  await (await navEntry(page, 'lab')).click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab$/)
  await expect(page.getByTestId('lab-list-pane')).toBeVisible()
})

test('The Lab entry is in the phone More sheet (R59)', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 })
  await withList(page)
  await page.goto(rp('/ideas'))
  await page.getByTestId('tab-more').click()
  await page.getByTestId('sheet-lab').click()
  await expect(page).toHaveURL(/\/r\/alpha\/lab$/)
  await expect(page.getByTestId('lab-list-pane')).toBeVisible()
})

// -- list interactions -----------------------------------------------------------------------------------------

test('Clicking a row opens that experiment in the reading pane (R74)', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 })
  await withList(page)
  await page.goto(rp('/lab'))
  await expect(page.getByTestId('verdict-guide')).toBeVisible() // nothing selected: how to read a verdict
  await page.locator('#experiment-65').click()
  await expect(page).toHaveURL(/\/lab\/65$/)
  const pane = page.getByTestId('lab-pane')
  await expect(pane.getByRole('heading', { name: 'Does Sonnet 5.6 name the right files more often than Haiku 5.5?' })).toBeVisible()
  await expect(page.getByTestId('lab-list-pane')).toBeVisible() // the list stays beside it
  await expect(page.locator('#back-to-list')).toBeHidden() // no back link on a wide screen
  // the list stayed mounted: the same row is the open one, and another click moves the pane only
  await expect(page.locator('#experiment-65')).toHaveAttribute('aria-current', 'page')
  await page.locator('#experiment-66').click()
  await expect(pane.getByRole('heading', { name: /Fable 5.2/ })).toBeVisible()
  // an unknown number says so
  await page.goto(rp('/lab/999'))
  await expect(page.getByRole('heading', { name: 'There is no experiment 999' })).toBeVisible()
})

test('Show N more of M reveals up to 20 more ended experiments (R75)', async ({ page }) => {
  await withList(page)
  await page.goto(rp('/lab'))
  const ended = page.getByTestId('lab-group-ended')
  await expect(ended.locator('li')).toHaveCount(20)
  await ended.getByTestId('show-more-ended').click()
  await expect(ended.locator('li')).toHaveCount(40)
  await expect(ended.getByTestId('show-more-ended')).toHaveText('Show 20 more of 24')
  await ended.getByTestId('show-more-ended').click()
  await expect(ended.locator('li')).toHaveCount(60)
  await expect(ended.getByTestId('show-more-ended')).toHaveText('Show 4 more of 4')
  await ended.getByTestId('show-more-ended').click()
  await expect(ended.locator('li')).toHaveCount(64)
  await expect(ended.getByTestId('show-more-ended')).toHaveCount(0)
})

test('The list calls only the documented Lab API (R40)', async ({ page }) => {
  await withList(page)
  const seen = labRequests(page)
  await page.goto(rp('/lab'))
  await expect(page.getByTestId('lab-group-waits')).toBeVisible()
  expect([...new Set(seen)]).toEqual(['GET /api/repos/alpha/lab/experiments'])
  await page.locator('#experiment-67').click()
  await expect(page.getByTestId('lab-pane')).toBeVisible()
  // opening a row reads that one experiment (#1419) and nothing else
  await expect.poll(() => [...new Set(seen)]).toEqual(['GET /api/repos/alpha/lab/experiments', 'GET /api/repos/alpha/lab/experiments/67'])
})
