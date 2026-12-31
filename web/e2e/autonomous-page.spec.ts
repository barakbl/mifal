// #1535: the page of an autonomous umbrella, in dark and light, on a phone (360), an unfolded iPhone (951x669 and 669x951) and a
// desktop. The run, the result, the log and the checks are served by the page (`page.route`) from src/features/umbrella/fixtures.ts:
// the toggle and a started umbrella would change every other spec on the shared server. The server side is in
// server/tests/test_autonomous_umbrella.py and test_umbrella_gate.py.
import { expect, test, type Page, type Route } from '@playwright/test'
import { buildRun } from '../src/features/runs/fixtures'
import { checksOf, lanesOf, logOf, resultOf, UMBRELLA, type Scenario } from '../src/features/umbrella/fixtures'
import { noHorizontalScroll, rp } from './helpers'
import { shoot } from './spec-shots'

const TOGGLE = 'mifal-1522-autonomous-umbrella'
const features = { toggles: [{ name: TOGGLE, description: '', state: 'on', ticket: null, pr: null, created_at: '2026-12-27T00:00:00Z', changed_at: '2026-12-27T00:00:00Z', changed_by: 'owner', declared: true, cleanup: false }], new: [] }
const SIZES = [
  { name: '360', width: 360, height: 780 },
  { name: 'unfolded iPhone, open', width: 951, height: 669 },
  { name: 'unfolded iPhone, tall', width: 669, height: 951 },
  { name: 'desktop', width: 1440, height: 900 },
]

const fixture = (page: Page, scenario: Scenario, seen: { body: unknown }[] = [], lanes = false) => {
  const run = buildRun({ ticket: String(UMBRELLA), seq: 1, kind: 'umbrella', status: 'running', workflow_id: 'default' }, [])
  const json = (route: Route, body: unknown) => route.fulfill({ json: body })
  return Promise.all([
    page.route('**/api/features', (r) => json(r, features)),
    page.route(`**/api/repos/alpha/runs/${UMBRELLA}/1`, (r) => json(r, { ...run, autonomous_seq: 1 })),
    page.route(`**/api/repos/alpha/runs?ticket=${UMBRELLA}**`, (r) => json(r, [])),
    page.route(`**/api/repos/alpha/runs/${UMBRELLA}/1/events`, (r) => json(r, [])),
    page.route(`**/api/repos/alpha/umbrella/${UMBRELLA}/result`, (r) => json(r, lanes ? { ...resultOf(scenario), lanes: lanesOf() } : resultOf(scenario))),
    page.route(`**/api/repos/alpha/umbrella/${UMBRELLA}/log`, (r) => json(r, logOf())),
    page.route(`**/api/repos/alpha/umbrella/${UMBRELLA}/fix`, async (r) => { seen.push({ body: r.request().postDataJSON() }); await json(r, resultOf(scenario)) }),
    page.route('**/api/repos/alpha/umbrella/autonomous/checks', (r) => json(r, checksOf())),
  ])
}

const SCENARIOS: [Scenario, string][] = [['running', 'running'], ['everything_met', 'everything-met'], ['some_not_met', 'some-not-met'], ['limit', 'stopped-at-the-limit'], ['ready_with_remarks', 'ready-with-remarks']]

for (const [scenario, state] of SCENARIOS) {
  test(`the page, ${state}: pictures in dark and light, on a phone and a desktop`, async ({ page }) => {
    await fixture(page, scenario)
    await page.goto(rp(`/runs/${UMBRELLA}/1`))
    await expect(page.getByTestId('autonomous-page')).toBeVisible()
    await shoot(page, ['autonomous-page'], 'autonomous-umbrella-page', state, async () => {
      await expect(page.getByTestId('umbrella-now')).toBeVisible()
      expect(await noHorizontalScroll(page)).toBe(true)
    })
  })
}

for (const size of SIZES) {
  for (const theme of ['dark', 'light'] as const) {
    test(`some not met at ${size.name} (${theme}): no sideways scroll, nothing cut off, the bar is visible`, async ({ page }) => {
      await page.setViewportSize({ width: size.width, height: size.height })
      await page.emulateMedia({ colorScheme: theme })
      await fixture(page, 'some_not_met')
      await page.goto(rp(`/runs/${UMBRELLA}/1`))
      const bar = page.getByTestId('decision-bar')
      await expect(bar).toBeVisible()
      expect(await noHorizontalScroll(page)).toBe(true)
      const box = (await bar.boundingBox())!
      expect(box.x).toBeGreaterThanOrEqual(-1)
      expect(box.x + box.width).toBeLessThanOrEqual(size.width + 1)
      expect(box.y + box.height).toBeLessThanOrEqual(size.height + 1)
      // on a phone the bar sits above the tab bar, not under it
      if (size.width < 768) expect(box.y + box.height).toBeLessThanOrEqual(size.height - 50)
    })
  }
}

test('on a 360 px phone the first view shows the summary, the first open promise and the bar', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 })
  await fixture(page, 'some_not_met')
  await page.goto(rp(`/runs/${UMBRELLA}/1`))
  const view = page.viewportSize()!
  for (const id of ['result-summary', 'decision-bar']) {
    const box = (await page.getByTestId(id).boundingBox())!
    expect(box.y, id).toBeGreaterThanOrEqual(0)
    expect(box.y + box.height, id).toBeLessThanOrEqual(view.height)
  }
  const first = page.getByTestId('part-not-met').getByTestId('result-row').first()
  await expect(first).toBeVisible()
  const row = (await first.boundingBox())!
  const bar = (await page.getByTestId('decision-bar').boundingBox())!
  expect(row.y).toBeGreaterThanOrEqual(0)
  expect(row.y + 40).toBeLessThanOrEqual(bar.y) // the promise's text is above the bar, not under it
})

test('with the keyboard alone: choose a row, write words, send', async ({ page }) => {
  const seen: { body: unknown }[] = []
  await page.setViewportSize({ width: 1440, height: 900 })
  await fixture(page, 'some_not_met', seen)
  await page.goto(rp(`/runs/${UMBRELLA}/1`))
  const first = page.getByTestId('row-choice').first()
  await first.focus()
  await page.keyboard.press('Space')
  await expect(first).toBeChecked()
  await expect(page.getByTestId('bar-main')).toHaveText(/Fix 1 chosen/)
  await page.getByTestId('bar-words').focus()
  await page.keyboard.type('Keep the tags')
  await page.getByTestId('bar-main').focus()
  await page.keyboard.press('Enter')
  await expect.poll(() => seen.length).toBe(1)
  expect(seen[0].body).toEqual({ rows: ['promise:C7'], words: 'Keep the tags' })
})

test('ready with remarks at 360: no sideways scroll, tick two remarks, open Details, send', async ({ page }) => {
  const seen: { body: unknown }[] = []
  await page.setViewportSize({ width: 360, height: 780 })
  await fixture(page, 'ready_with_remarks', seen)
  await page.goto(rp(`/runs/${UMBRELLA}/1`))
  await expect(page.getByTestId('summary-why')).toHaveText('Ready to merge. 1 check could not run.')
  expect(await noHorizontalScroll(page)).toBe(true)
  const rows = page.getByTestId('part-remarks').getByTestId('result-row')
  await expect(rows).toHaveCount(8)
  await rows.first().getByTestId('remark-details').locator('summary').click()
  await expect(rows.first().getByTestId('remark-details')).toContainText('Suggested fix: Leave the picture out')
  expect(await noHorizontalScroll(page)).toBe(true)
  await rows.nth(0).getByTestId('row-choice').check()
  await rows.nth(1).getByTestId('row-choice').check()
  await page.getByTestId('bar-main').click()
  await expect.poll(() => seen.length).toBe(1)
  expect(seen[0].body).toEqual({ rows: ['remark:00000001', 'remark:00000002'], words: '' })
})

for (const size of [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1440, height: 900 }]) {
  for (const theme of ['dark', 'light'] as const) {
    test(`the numbers for each lane at ${size.name} (${theme}): both lanes show and nothing scrolls sideways`, async ({ page }) => {
      await page.setViewportSize({ width: size.width, height: size.height })
      await page.emulateMedia({ colorScheme: theme })
      await fixture(page, 'everything_met', [], true)
      await page.goto(rp(`/runs/${UMBRELLA}/1`))
      const cards = page.getByTestId('umbrella-lane')
      await expect(cards).toHaveCount(2)
      await expect(cards.first().getByTestId('lane-review')).toHaveText('2 blocking, 3 smaller')
      await expect(cards.nth(1).getByTestId('lane-final')).toHaveText('not reviewed')
      expect(await noHorizontalScroll(page)).toBe(true)
      for (let i = 0; i < 2; i++) {
        const box = (await cards.nth(i).boundingBox())!
        expect(box.x).toBeGreaterThanOrEqual(-1)
        expect(box.x + box.width).toBeLessThanOrEqual(size.width + 1)
      }
    })
  }
}

test('the start window: the choice, the checks and Start, in dark and light', async ({ page }) => {
  await page.route('**/api/features', (r) => r.fulfill({ json: features }))
  await page.route('**/api/repos/alpha/umbrella/autonomous/checks', (r) => r.fulfill({ json: checksOf(true) }))
  await page.goto('/triage?repo=alpha')
  await page.getByTestId('triage-new-ticket').click()
  await page.getByTestId('ticket-mode-autonomous').click()
  await expect(page.getByTestId('check-base_green')).toBeVisible()
  await expect(page.getByTestId('auto-start')).toBeDisabled()
  await shoot(page, ['autonomous-start'], 'autonomous-umbrella-start', 'red-check', async () => {
    await expect(page.getByTestId('autonomous-start')).toBeVisible()
    expect(await noHorizontalScroll(page)).toBe(true)
  })
})

// #1571: the new texts on a 390 px phone, in dark and light: "On hold", "Could not refresh. Shown as of ..", "Choose up to 30" and the
// two chips of the card. The server side is in server/tests/test_umbrella_reaches_owner.py.
for (const theme of ['dark', 'light'] as const) {
  test(`on hold, a lost refresh and too many rows at 390 px (${theme}): the texts fit and nothing scrolls sideways`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.emulateMedia({ colorScheme: theme })
    const many = {
      ...resultOf('some_not_met'),
      not_met: Array.from({ length: 31 }, (_, i) => ({ id: `promise:P${i}`, text: `Promise number ${i} that is not met yet`, state: 'not_met' as const, why: 'red', tried: [] as number[] })),
    }
    await fixture(page, 'some_not_met')
    let lost = false
    await page.route(`**/api/repos/alpha/umbrella/${UMBRELLA}/result`, (r) => (lost ? r.fulfill({ status: 500, json: { detail: 'error: boom' } }) : r.fulfill({ json: many })))
    await page.goto(rp(`/runs/${UMBRELLA}/1`))
    const boxes = page.getByTestId('row-choice')
    await expect(boxes.first()).toBeVisible()
    for (let i = 0; i < 31; i++) await boxes.nth(i).check()
    await expect(page.getByTestId('bar-too-many')).toHaveText('Choose up to 30')
    await expect(page.getByTestId('bar-main')).toBeDisabled()
    lost = true
    // the page asks again every 15 s: wait for that refresh (the event, not a sleep)
    await expect(page.getByTestId('umbrella-stale')).toHaveText(/^Could not refresh\. Shown as of \d{2}:\d{2}\.$/, { timeout: 30_000 })
    await expect(page.getByTestId('autonomous-page')).toBeVisible()
    await expect(boxes.nth(30)).toBeChecked()
    expect(await noHorizontalScroll(page)).toBe(true)
    for (const id of ['umbrella-stale', 'bar-too-many']) {
      const box = (await page.getByTestId(id).boundingBox())!
      expect(box.x + box.width, id).toBeLessThanOrEqual(391)
    }
  })

  test(`an umbrella on hold says so at 390 px (${theme})`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.emulateMedia({ colorScheme: theme })
    await fixture(page, 'running')
    await page.route(`**/api/repos/alpha/umbrella/${UMBRELLA}/result`, (r) => r.fulfill({ json: { ...resultOf('running'), on_hold: true, now: 'On hold: move it to Ready to go on' } }))
    await page.goto(rp(`/runs/${UMBRELLA}/1`))
    await expect(page.getByTestId('umbrella-now')).toHaveText('On hold: move it to Ready to go on')
    expect(await noHorizontalScroll(page)).toBe(true)
  })
}
