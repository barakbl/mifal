// Export to PDF (#1446). The button of an experiment's page, with the PDF route answered from the page (working, saved and each error);
// the print view (`?print=1`) on paper-width and in print media; and one test that runs the real chain (server, Chromium, the PDF read back)
// through server/tests/test_lab_pdf_browser.py, which fails instead of skipping when Chromium is missing. Pictures (360, 951 x 669 and
// desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts.
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page, type Route } from '@playwright/test'
import { labDecided, labDetail, labEnded, labStopped, MANY } from '../src/features/lab/fixtures'
import { rp } from './helpers'
import { shoot, SHOTS } from './spec-shots'

// a route handler that calls route.fetch() must not outlive the test ("route.fetch: Test ended")
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json

const TOGGLE = 'mifal-1384-lab'
const LIST = '**/api/repos/alpha/lab/experiments'
const DETAIL = /\/api\/repos\/alpha\/lab\/experiments\/(\d+)$/
const PDF = /\/api\/repos\/alpha\/lab\/experiments\/(\d+)\/pdf$/
const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body })
const row = (id: number) => MANY.items.find((e) => e.id === id)!
const REQ = 'R-1446'

/** 65 is counted, 64 decided, 63 stopped, 66 running, 67 waits for approval. */
function detailOf(id: number) {
  const base = { id, question: row(id).question, updated: row(id).updated }
  switch (id) {
    case 65: return labEnded('clear', { ...base, state: 'counted' })
    case 64: return labDecided('leaning', 'new_experiment', 'Promising, but not enough.', base)
    case 63: return labStopped(base)
    case 67: return labDetail({ ...base })
    default: return labDetail({ ...base, state: 'running', replicates: null, locked_at: '2026-12-21T09:30:00+00:00', progress: { tickets: 20, counted: 7, left_out: 0, to_come: 13 }, budget: { limit_usd: 36, spent_usd: 10.72, held_usd: 0, left_usd: 25.28 } })
  }
}

/** The real toggles with the Lab on. A page that navigates away while the answer is read leaves nothing to answer: that is no failure. */
async function withToggleOn(route: Route) {
  try {
    const real = (await (await route.fetch()).json()) as { toggles: { name: string; state: string }[] }
    await json(route, { ...real, toggles: real.toggles.map((t) => (t.name === TOGGLE ? { ...t, state: 'on' } : t)) })
  } catch (error) {
    if (!/disposed|closed|aborted|interrupted/i.test(String(error))) throw error
  }
}

async function withLab(page: Page, pdf?: (route: Route) => Promise<void>) {
  await page.route('**/api/features', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    await withToggleOn(route)
  })
  await page.route(LIST, (route) => json(route, MANY))
  await page.route(DETAIL, (route) => json(route, detailOf(Number(DETAIL.exec(new URL(route.request().url()).pathname)![1]))))
  if (pdf) await page.route(PDF, pdf)
}

const noSideways = (page: Page) => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
const button = (page: Page) => page.getByRole('button', { name: /Export to PDF|Making the PDF/ })

const PHONE_OPEN = { width: 951, height: 669 }

/** The 951 x 669 picture of an unfolded iPhone (spec-shots.ts has 360 and desktop only), light and dark, beside the others. */
async function shootOpenPhone(page: Page, state: string) {
  for (const theme of ['light', 'dark'] as const) {
    await page.setViewportSize(PHONE_OPEN)
    await page.emulateMedia({ colorScheme: theme })
    await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
    const file = path.join(SHOTS, `lab-pdf--${state}`, `iphone-open-${theme}.png`)
    fs.mkdirSync(path.dirname(file), { recursive: true })
    await page.screenshot({ path: file, fullPage: true })
  }
}

test('the button sits with the number and the state, 44 px high on a phone, in every state', async ({ page }) => {
  await withLab(page)
  for (const [id, state] of [[67, 'waiting'], [66, 'running'], [65, 'counted'], [64, 'decided'], [63, 'stopped']] as const) {
    for (const size of [{ width: 360, height: 780 }, PHONE_OPEN, { width: 1280, height: 860 }]) {
      await page.setViewportSize(size)
      await page.goto(rp(`/lab/${id}`))
      const b = button(page)
      await expect(b, state).toBeVisible()
      await expect(b, state).toHaveText('Export to PDF')
      const box = (await b.boundingBox())!
      const pane = (await page.getByTestId('lab-pane').boundingBox())!
      expect(box.x + box.width, `${state} at ${size.width}: inside the page`).toBeLessThanOrEqual(size.width)
      expect(box.x, state).toBeGreaterThanOrEqual(pane.x)
      if (size.width < 768) expect(box.height, `${state} at ${size.width}: a touch target`).toBeGreaterThanOrEqual(44)
      // beside the number and the state: the same row, at the top of the pane
      const numberBox = (await page.getByText(`Experiment ${id}`, { exact: true }).boundingBox())!
      expect(Math.abs(box.y + box.height / 2 - (numberBox.y + numberBox.height / 2)), `${state} at ${size.width}`).toBeLessThan(box.height)
      await noSideways(page)
    }
  }
})

test('it shows that it works, cannot be pressed again, and saves the file (shots: idle and working)', async ({ page }) => {
  let release: () => void = () => {}
  const gate = new Promise<void>((resolve) => { release = resolve })
  let calls = 0
  await withLab(page, async (route) => {
    calls++
    await gate
    await route.fulfill({ status: 200, body: '%PDF-1.4 fake', headers: { 'Content-Type': 'application/pdf', 'Content-Disposition': 'attachment; filename="experiment-65.pdf"' } })
  })
  await page.goto(rp('/lab/65'))
  await expect(button(page)).toBeVisible()
  await shoot(page, REQ, 'lab-pdf', 'idle', async () => { await expect(button(page)).toHaveText('Export to PDF') })
  await shootOpenPhone(page, 'idle')
  await page.setViewportSize({ width: 360, height: 780 })
  const download = page.waitForEvent('download')
  await button(page).click()
  await expect(button(page)).toHaveText('Making the PDF')
  await expect(button(page)).toBeDisabled()
  await expect(button(page)).toHaveAttribute('aria-busy', 'true')
  await shoot(page, REQ, 'lab-pdf', 'working', async () => { await expect(button(page)).toHaveText('Making the PDF') })
  await shootOpenPhone(page, 'working')
  await button(page).click({ force: true, timeout: 1000 }).catch(() => {}) // a press on a disabled button sends nothing
  release()
  const file = await download
  expect(file.suggestedFilename()).toBe('experiment-65.pdf')
  await expect(button(page)).toHaveText('Export to PDF')
  await expect(button(page)).toBeEnabled()
  expect(calls).toBe(1)
})

for (const [name, status, words] of [
  ['chromium missing', 503, 'error: Chromium is not installed. next: install the browser with `python -m playwright install chromium`'],
  ['time limit', 504, 'error: the PDF was not ready after 60 seconds. next: try again'],
  ['another PDF', 409, 'error: another PDF is still being made. next: try again in a minute'],
  ['page error', 502, 'error: the page of experiment 65 could not be printed. next: open the experiment, then try again'],
] as const) {
  test(`an error shows the server's words and Try again: ${name}`, async ({ page }) => {
    let fail = true
    await withLab(page, async (route) => {
      if (fail) await json(route, { detail: words }, status)
      else await route.fulfill({ status: 200, body: '%PDF-1.4 fake', headers: { 'Content-Type': 'application/pdf' } })
    })
    await page.goto(rp('/lab/65'))
    await button(page).click()
    const box = page.getByTestId('lab-error')
    await expect(box).toContainText('The PDF could not be made.')
    await expect(box).toContainText(words)
    await expect(button(page)).toBeEnabled()
    if (status === 503) {
      await shoot(page, REQ, 'lab-pdf', 'error', async () => { await expect(page.getByTestId('lab-error')).toBeVisible() })
      await shootOpenPhone(page, 'error')
    }
    await noSideways(page)
    fail = false
    const download = page.waitForEvent('download')
    await box.getByRole('button', { name: 'Try again' }).click()
    await download
    await expect(page.getByTestId('lab-error')).toHaveCount(0)
  })
}

test('the print view at paper width, in print media, is the page without its chrome and nothing is wider than the sheet', async ({ page }) => {
  await withLab(page)
  for (const id of [67, 66, 65, 63]) {
    await page.setViewportSize({ width: 860, height: 1200 })
    await page.emulateMedia({ media: 'print', colorScheme: 'light' })
    await page.goto(rp(`/lab/${id}?print=1`))
    const root = page.locator('[data-print-root]')
    await expect(root, String(id)).toHaveAttribute('data-print-state', 'ready')
    await expect(page.locator('html')).not.toHaveClass(/dark/)
    for (const sel of ['nav', 'button', 'form', 'a', 'input', '[data-testid="lab-list-pane"]', 'header']) await expect(page.locator(sel), `${id}: ${sel}`).toHaveCount(0)
    for (const stage of ['question', 'plan', 'approval', 'run', 'verdict']) await expect(page.locator(`li[data-step="${stage}"]`), `${id}: ${stage}`).toBeVisible()
    await noSideways(page)
    const wide = await page.evaluate(() => {
      const main = document.querySelector('[data-print-root]')!.getBoundingClientRect()
      return [...document.querySelectorAll('[data-print-root] *')].filter((e) => e.getBoundingClientRect().right > main.right + 1).map((e) => `${e.tagName}.${e.className}`.slice(0, 80))
    })
    expect(wide, `${id}: nothing wider than the sheet`).toEqual([])
  }
  // the page itself stays dark when the app is dark; only the print view is forced light by the server's own browser
  await page.emulateMedia({ media: 'screen', colorScheme: 'dark' })
  await page.goto(rp('/lab/65'))
  await expect(page.locator('html')).toHaveClass(/dark/)
})

test('the print view of an experiment that is not there is an error the server can read', async ({ page }) => {
  await page.route('**/api/features', withToggleOn)
  await page.route(DETAIL, (route) => json(route, { detail: 'error: no experiment 999999. next: mifal lab list', reason: 'lab_refused' }, 404))
  await page.goto(rp('/lab/999999?print=1'))
  await expect(page.locator('[data-print-root]')).toHaveAttribute('data-print-state', 'error')
  await expect(page.locator('[data-print-root]')).toHaveAttribute('data-print-error', /no experiment 999999/)
})

test('the real chain: the server prints the page in Chromium and the PDF is read back (server/tests/test_lab_pdf_browser.py)', async () => {
  test.setTimeout(900_000)
  const env = { ...process.env, MIFAL_REQUIRE_PDF: '1', MIFAL_WEB_DIST: path.resolve(process.cwd(), 'dist') }
  delete env.MIFAL_BIND_HOST
  try {
    execFileSync('uv', ['run', 'pytest', 'tests/test_lab_pdf_browser.py', '-q', '-p', 'no:randomly'], { cwd: path.resolve(process.cwd(), '..', 'server'), env, stdio: 'pipe', timeout: 800_000 })
  } catch (error) {
    const e = error as { stdout?: Buffer; stderr?: Buffer }
    throw new Error(`test_lab_pdf_browser.py failed:\n${e.stdout?.toString() ?? ''}\n${e.stderr?.toString() ?? ''}`)
  }
})
