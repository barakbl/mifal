// The result of an ended experiment (#1421, design #1408): the five verdicts, the self-check and the error view. The Lab API is
// answered from the page, so each state is exact and nothing is paid. Screenshots (the whole page; 360 and desktop, light and dark)
// go to $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts.
import { expect, test, type Page, type Route } from '@playwright/test'
import { labDecided, labEnded, labResult, MANY } from '../src/features/lab/fixtures'
import type { LabVerdict } from '../src/lib/api/types'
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

/** Which ended row shows which result: 65 waits for a decision (counted), the others are decided; 58 is the self-check. */
const KIND: Record<number, LabVerdict | 'self_check'> = { 65: 'clear', 64: 'leaning', 61: 'no_difference_seen', 60: 'worse', 59: 'not_proven', 58: 'self_check' }

const NOTE = 'Promising, but not enough. Try it on tickets we have not used yet.'

function detailOf(id: number) {
  const r = row(id)
  const base = { id, question: r.question, updated: r.updated }
  return r.state === 'counted' ? labEnded(KIND[id], { ...base, state: 'counted' }) : labDecided(KIND[id], 'new_experiment', NOTE, base)
}

async function withLab(page: Page, detail: (route: Route, id: number) => Promise<void> | void = (route, id) => json(route, detailOf(id))) {
  await page.route('**/api/features', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    const real = (await (await route.fetch()).json()) as { toggles: { name: string; state: string }[] }
    await json(route, { ...real, toggles: real.toggles.map((t) => (t.name === TOGGLE ? { ...t, state: 'on' } : t)) })
  })
  await page.route(LIST, (route) => json(route, MANY))
  await page.route(DETAIL, (route) => detail(route, Number(DETAIL.exec(new URL(route.request().url()).pathname)![1])))
}

const noSideways = (page: Page) => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
const result = (page: Page) => page.getByTestId('verdict-result')
const fontSize = (loc: ReturnType<Page['locator']>) => loc.evaluate((el) => parseFloat(getComputedStyle(el).fontSize))

async function open(page: Page, id: number) {
  await withLab(page)
  await page.goto(rp(`/lab/${id}`))
  await expect(result(page)).toBeVisible()
}

const VERDICTS: [number, string, string, string, string, string][] = [
  [64, 'verdict-leaning', 'Leaning to B', 'looks better by 5.5 points, but the range still touches zero, so chance could explain it.', 'B looks better, but the range still touches zero. Repeat it before you rely on it.', 'R20'],
  [61, 'verdict-no-difference', 'No difference seen', 'No difference worth having: on average the two sides are less than 5 points apart.', 'Any difference is smaller than the smallest one worth having.', 'R21'],
  [60, 'verdict-worse', 'B is worse', 'named the right files less often: 9.3 points worse on average.', "The whole range is on A's side of zero. The change does harm.", 'R22'],
  [59, 'verdict-not-proven', 'Not proven', 'The tickets disagree too much to say which side is better.', 'The range is so wide that B could be better or worse. It needs more tickets.', 'R23'],
]

test('Experiment result · counted (R16, R37, R101)', async ({ page }) => {
  await open(page, 65)
  await expect(page.getByTestId('verdict-name')).toHaveText('Clear difference')
  // R37: every figure is the server's
  await expect(page.getByTestId('verdict-counts')).toHaveText('B was better on 15, equal on 3 and worse on 2 of 20 tickets.')
  await expect(page.getByTestId('range-figure')).toContainText('B is 9.5 points better on average. The real difference is most likely between +5.7 and +13.3.')
  const cells = (name: string) => page.getByTestId('side-table').getByRole('row', { name: new RegExp(name) }).getByRole('cell').allTextContents()
  expect(await cells('File match, average')).toEqual(['61 %', '70 %'])
  expect(await cells('Cost of one plan')).toEqual(['$0.12', '$0.36'])
  expect(await cells('Time for one plan')).toEqual(['1.9 min', '3.6 min'])
  expect(await cells('Cost of all plans')).toEqual(['$2.40', '$7.20'])
  await expect(page.getByTestId('verdict-limit')).toContainText('File match only says whether the plan named the right files. It does not say whether the code that followed was good.')
  await expect(page.getByTestId('verdict-tickets')).toContainText('20 counted, 2 tickets left out.')
  await expect(page.getByTestId('verdict-tickets').getByRole('button', { name: /#229/ })).toContainText('Left out') // its reason is in the Run step and in the open row
  // R101: each decision choice is a full-width bordered radio card
  const cards = page.getByTestId('decision-form').locator('label:has(input[type="radio"])')
  await expect(cards).toHaveCount(3)
  const fieldset = await page.getByTestId('decision-form').locator('fieldset').evaluate((el) => (el.querySelector(':scope > div') as HTMLElement).getBoundingClientRect().width)
  for (const card of await cards.all()) {
    const box = await card.evaluate((el) => ({ width: el.getBoundingClientRect().width, border: parseFloat(getComputedStyle(el).borderTopWidth) }))
    expect(box.border).toBeGreaterThan(0)
    expect(Math.abs(box.width - fieldset)).toBeLessThanOrEqual(1)
  }
  await shoot(page, ['R16', 'R37', 'R101'], 'experiment-result', 'counted', async () => { await expect(result(page)).toBeVisible(); await noSideways(page) })
})

test('Experiment result · verdict: clear (R19, R96, R97, R98)', async ({ page }) => {
  await open(page, 65)
  await expect(page.getByTestId('verdict-name')).toHaveText('Clear difference')
  await expect(page.getByTestId('verdict-reason')).toHaveText('High effort named the right files more often: 9.5 points better on average, and chance alone is an unlikely reason.')
  await expect(page.getByTestId('verdict-meaning')).toHaveText("The whole range is on B's side of zero, and the gain is large enough to matter.")
  // R96: the verdict name is the largest text of the step and larger than the title
  const name = await fontSize(page.getByTestId('verdict-name'))
  const others = await result(page).locator('p, th, td, h4, caption').evaluateAll((els) => els.filter((el) => el.getAttribute('data-testid') !== 'verdict-name').map((el) => parseFloat(getComputedStyle(el).fontSize)))
  expect(name).toBeGreaterThan(Math.max(...others))
  expect(name).toBeGreaterThan(await fontSize(page.getByTestId('lab-pane').getByRole('heading', { level: 2 })))
  // R97: the chart
  const figure = page.getByTestId('range-figure')
  const scale = page.getByTestId('range-scale')
  await expect(figure).toContainText('A better')
  await expect(figure).toContainText('B better')
  await expect(figure.getByText('0', { exact: true })).toBeVisible()
  for (const part of ['zero', 'band', 'bar', 'dot']) await expect(scale.locator(`[data-part="${part}"]`)).toBeVisible()
  await expect(figure).toContainText('Dot: average. Bar: where the real difference most likely is. Grey band: under 5 points, too small to matter.')
  // R98: headers A and B with the names of the settings, numbers on the right
  const table = page.getByTestId('side-table')
  await expect(table.getByRole('columnheader', { name: /^A\s*Medium effort$/ })).toBeVisible()
  await expect(table.getByRole('columnheader', { name: /^B\s*High effort$/ })).toBeVisible()
  for (const td of await table.locator('tbody td').all()) expect(await td.evaluate((el) => getComputedStyle(el).textAlign)).toBe('right')
  await shoot(page, ['R19', 'R96', 'R97', 'R98'], 'experiment-result', 'verdict-clear', async () => { await expect(result(page)).toBeVisible(); await noSideways(page) })
})

for (const [id, state, title, reason, meaning, req] of VERDICTS) {
  test(`Experiment result · ${state.replace('verdict-', 'verdict: ').replace(/-/g, ' ')} (${req})`, async ({ page }) => {
    await open(page, id)
    await expect(page.getByTestId('verdict-name')).toHaveText(title)
    await expect(page.getByTestId('verdict-reason')).toContainText(reason)
    await expect(page.getByTestId('verdict-meaning')).toHaveText(meaning)
    await shoot(page, [req], 'experiment-result', state, async () => { await expect(result(page)).toBeVisible(); await noSideways(page) })
  })
}

const CHART_VIEWPORTS = [{ width: 360, height: 780 }, { width: 951, height: 669 }, { width: 1280, height: 860 }]

for (const [name, over] of [['experiment 1', { mean_difference: 0.221, low: 0.0495, high: 0.392 }], ['100 points', { mean_difference: 1, low: 0.6, high: 1 }]] as const) {
  test(`Experiment result · the chart's dot is inside the bar and the chart, ${name} (#1453)`, async ({ page }) => {
    await withLab(page, (route) => json(route, labEnded('clear', { id: 65, state: 'counted', min_difference: 0.1, result: labResult('clear', over) })))
    await page.goto(rp('/lab/65'))
    await expect(result(page)).toBeVisible()
    for (const vp of CHART_VIEWPORTS) {
      for (const theme of ['light', 'dark'] as const) {
        await page.setViewportSize(vp)
        await page.emulateMedia({ colorScheme: theme })
        await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
        const box = async (sel: string) => (await page.getByTestId('range-figure').locator(sel).first().boundingBox())!
        const scale = await box('[data-testid="range-scale"]')
        const dot = await box('[data-part="dot"]')
        const bar = await box('[data-part="bar"]')
        expect(dot.x).toBeGreaterThanOrEqual(scale.x - 0.5)
        expect(dot.x + dot.width).toBeLessThanOrEqual(scale.x + scale.width + 0.5)
        const centre = dot.x + dot.width / 2
        expect(centre).toBeGreaterThanOrEqual(bar.x - 0.5)
        expect(centre).toBeLessThanOrEqual(bar.x + bar.width + 0.5)
        const track = await box('[data-part="track"]')
        if (name === 'experiment 1') expect(Math.abs((centre - track.x) / track.width - 0.776)).toBeLessThan(0.005)
        // the numbers and words on the axis do not overlap
        const labels = await page.getByTestId('range-figure').locator('div[aria-hidden]').last().locator('span:not(:has(span))').evaluateAll((els) => els.map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.right] }))
        labels.sort((a, b) => a[0] - b[0])
        for (let i = 1; i < labels.length; i++) expect(labels[i][0]).toBeGreaterThanOrEqual(labels[i - 1][1] - 0.5)
        expect(labels.length).toBe(5)
      }
    }
  })
}

test('Experiment result · self-check (R24, R99)', async ({ page }) => {
  await open(page, 58)
  await expect(page.getByTestId('verdict-name')).toHaveText('Self-check passed')
  await expect(page.getByTestId('verdict-reason')).toHaveText('The Lab works as it should: two equal sides came out equal.')
  await expect(page.getByTestId('verdict-counts')).toContainText('Second side was better on 4, equal on 5 and worse on 3 of 12 tickets.')
  await expect(page.getByTestId('self-check-note')).toContainText('Nothing to decide')
  await expect(page.getByTestId('self-check-note')).toContainText('A self-check tests the Lab, not a setting. It is not counted as a Trial.')
  await shoot(page, ['R24', 'R99'], 'experiment-result', 'self-check', async () => { await expect(result(page)).toBeVisible(); await noSideways(page) })
})

test('Experiment result · error (R25)', async ({ page }) => {
  let fail = true
  await withLab(page, (route, id) => (fail ? json(route, { detail: 'error: the result file could not be read' }, 500) : json(route, detailOf(id))))
  await page.goto(rp('/lab/65'))
  const box = page.getByTestId('lab-error')
  await expect(box).toContainText('The result could not be loaded.')
  await expect(box).toContainText('The result is kept on disk. Try again in a moment.')
  await expect(page.getByTestId('lab-pane').getByRole('heading', { level: 2 })).toHaveText(row(65).question)
  await expect(page.getByTestId('lab-timeline')).toHaveCount(0)
  await shoot(page, ['R25'], 'experiment-result', 'error', async () => { await expect(box).toBeVisible(); await noSideways(page) })
  fail = false
  await box.getByRole('button', { name: 'Try again' }).click()
  await expect(result(page)).toBeVisible()
  await expect(box).toHaveCount(0)
})

test('Experiment result · the done steps unfold on their chevrons (R100)', async ({ page }) => {
  await open(page, 65)
  for (const id of ['question', 'plan', 'approval', 'run']) {
    const button = page.locator(`[data-step="${id}"] button[aria-expanded]`)
    await expect(button).toHaveAttribute('aria-expanded', 'false')
    await button.click()
    await expect(button).toHaveAttribute('aria-expanded', 'true')
    await button.click()
    await expect(button).toHaveAttribute('aria-expanded', 'false')
  }
  await expect(page.getByTestId('lab-summary-run')).toHaveText('20 tickets counted, $9.84 spent')
})
