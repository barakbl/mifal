// The decision, the stopped view, the plans of each ticket and Repeat (#1422, design #1408). The Lab API is answered from the page, so every
// state is exact and nothing is paid or written. Screenshots (the whole page; 360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR
// through spec-shots.ts.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test, type Page, type Route } from '@playwright/test'
import { labBlocks, labDecided, labDetail, labEnded, labStopped, labTicketPlans, MANY } from '../src/features/lab/fixtures'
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
const PLANS = /\/api\/repos\/alpha\/lab\/experiments\/(\d+)\/tickets\/(\d+)$/
const DECIDE = /\/api\/repos\/alpha\/lab\/experiments\/(\d+)\/decide$/
const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body })
const row = (id: number) => MANY.items.find((e) => e.id === id)!
const NOTE = 'Promising, but not enough. Try it on tickets we have not used yet.'

/** 65 waits for a decision, 64 is decided, 63 was stopped, 58 is the self-check, 66 runs. */
function detailOf(id: number) {
  const base = { id, question: row(id).question, updated: row(id).updated }
  switch (id) {
    case 65: return labEnded('clear', { ...base, state: 'counted' })
    case 64: return labDecided('leaning', 'new_experiment', NOTE, base)
    case 63: return labStopped(base)
    case 58: return labEnded('self_check', { ...base, state: 'counted' })
    default: return labDetail({ ...base, state: 'running', replicates: null, locked_at: '2026-12-21T09:30:00+00:00', progress: { tickets: 20, counted: 7, left_out: 0 }, estimate: null })
  }
}

/** The Lab answers from fixtures. `writes` collects every request that is not a GET to the Lab; `plans` every request for a ticket's plans. */
async function withLab(page: Page) {
  await page.route('**/api/features', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    const real = (await (await route.fetch()).json()) as { toggles: { name: string; state: string }[] }
    await json(route, { ...real, toggles: real.toggles.map((t) => (t.name === TOGGLE ? { ...t, state: 'on' } : t)) })
  })
  const writes: string[] = []
  const plans: string[] = []
  page.on('request', (r) => {
    const p = new URL(r.url()).pathname
    if (r.method() !== 'GET' && p.includes('/lab/')) writes.push(`${r.method()} ${p}`)
    if (p.includes('/tickets/')) plans.push(p)
  })
  await page.route('**/api/repos/alpha/lab/blocks', (route) => json(route, labBlocks())) // the repeat form reads the catalog too (#1460)
  await page.route(LIST, (route) => json(route, MANY))
  await page.route(DETAIL, (route) => json(route, detailOf(Number(DETAIL.exec(new URL(route.request().url()).pathname)![1]))))
  await page.route(PLANS, (route) => json(route, labTicketPlans(Number(PLANS.exec(new URL(route.request().url()).pathname)![2]))))
  return { writes, plans }
}

const noSideways = (page: Page) => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
const result = (page: Page) => page.getByTestId('verdict-result')
const ticketRow = (page: Page, n: number) => page.locator(`#ticket-${n}`)

async function open(page: Page, id: number) {
  const seen = await withLab(page)
  await page.goto(rp(`/lab/${id}`))
  await expect(result(page)).toBeVisible()
  return seen
}

test('Clicking Repeat on other tickets on any screen opens New experiment form (R62, f9)', async ({ page }) => {
  const seen = await withLab(page)
  for (const [id, screen] of [[65, 'counted'], [64, 'decided'], [63, 'stopped'], [58, 'self-check']] as const) {
    await page.goto(rp(`/lab/${id}`))
    await expect(result(page), screen).toBeVisible()
    await page.locator('#repeat').click()
    await expect(page, screen).toHaveURL(new RegExp(`/r/alpha/lab/new\\?repeat=${id}(&|$)`))
    await expect(page.getByTestId('lab-new'), screen).toBeVisible()
    await expect(page.locator('#repeat-note'), screen).toContainText(`The plan is filled in from experiment ${id}.`)
    await expect(page.getByRole('heading', { name: `Repeat experiment ${id}` }), screen).toBeVisible()
  }
  expect(seen.writes).toEqual([]) // opening the form saves and spends nothing
})

test('Experiment result · decided (R17, R102, R103)', async ({ page }) => {
  await open(page, 64)
  await expect(page.getByTestId('lab-pane').getByText('Decided', { exact: true }).first()).toBeVisible()
  const block = page.getByTestId('decision-block')
  await expect(block).toContainText('Your decision')
  await expect(page.getByTestId('decision-choice')).toHaveText('Test it again before deciding')
  await expect(page.getByTestId('decision-note')).toHaveText(NOTE)
  await expect(block).toContainText('Written down on 22 Dec 2026.')
  await expect(block).toContainText('Repeat opens a new form with this plan filled in. Nothing is saved or spent yet.')
  await expect(page.getByRole('radio')).toHaveCount(0) // no editable choice
  await expect(page.getByRole('button', { name: 'Save decision' })).toHaveCount(0)
  // R102: "B better" is bold, "Equal" is muted, "B worse" is bold red
  const style = (word: string) => page.getByTestId('ticket-outcome').filter({ hasText: new RegExp(`^${word}$`) }).first().evaluate((el) => {
    const c = getComputedStyle(el)
    return { weight: Number(c.fontWeight), color: c.color }
  })
  const better = await style('B better')
  const equal = await style('Equal')
  const worse = await style('B worse')
  expect(better.weight).toBeGreaterThanOrEqual(600)
  expect(worse.weight).toBeGreaterThanOrEqual(600)
  expect(equal.weight).toBeLessThan(600)
  const muted = await page.getByTestId('verdict-tickets').locator('p.text-muted-foreground').first().evaluate((el) => getComputedStyle(el).color)
  expect(equal.color).toBe(muted)
  expect(better.color).not.toBe(worse.color)
  // the page's colours are oklch(): paint one pixel to read it as red, green and blue
  const [r, g, b] = await page.evaluate((color) => {
    const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true })!
    ctx.fillStyle = color
    ctx.fillRect(0, 0, 1, 1)
    return Array.from(ctx.getImageData(0, 0, 1, 1).data).slice(0, 3)
  }, worse.color)
  expect(r).toBeGreaterThan(g + 40)
  expect(r).toBeGreaterThan(b + 40)
  // R103: tickets left out come last and read "Left out"
  const rows = page.getByTestId('ticket-row')
  const n = await rows.count()
  for (let i = n - 2; i < n; i++) {
    await expect(rows.nth(i)).toHaveAttribute('data-left-out', '')
    await expect(rows.nth(i)).toContainText('Left out')
  }
  await expect(page.locator('[data-testid="ticket-row"][data-left-out]')).toHaveCount(2)
  await shoot(page, ['R17', 'R102', 'R103'], 'experiment-result', 'decided', async () => { await expect(result(page)).toBeVisible(); await noSideways(page) })
})

test('Experiment result · stopped (R18, R104)', async ({ page }) => {
  await open(page, 63)
  await expect(page.getByTestId('verdict-name')).toHaveText('No verdict')
  await expect(page.getByTestId('verdict-reason')).toHaveText('You stopped it after 6 of 20 tickets (5 counted, 1 left out), so there is no verdict.')
  await expect(page.getByTestId('stop-reason')).toContainText('Why you stopped it')
  await expect(page.getByTestId('stop-reason')).toContainText('It costs more per ticket than I want to pay for plans.')
  // R104: no chart, no choices and no decision button other than Repeat
  await expect(page.getByTestId('range-figure')).toHaveCount(0)
  await expect(page.getByTestId('verdict-counts')).toHaveCount(0)
  await expect(page.getByRole('radio')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Save decision' })).toHaveCount(0)
  await expect(page.locator('#repeat')).toBeVisible()
  await expect(result(page).getByRole('button')).toHaveCount(0) // the view has no button at all: Repeat is a link
  await expect(result(page).getByRole('link', { name: 'Repeat on other tickets' })).toBeVisible()
  await expect(page.getByTestId('verdict-tickets').getByRole('button')).toHaveCount(6) // the ticket rows
  await expect(page.getByTestId('side-table')).toBeVisible()
  await expect(page.getByTestId('lab-summary-run')).toHaveText('5 tickets counted, $7.17 spent')
  await shoot(page, ['R18', 'R104'], 'experiment-result', 'stopped', async () => { await expect(result(page)).toBeVisible(); await noSideways(page) })
})

test('Per-ticket plans of both sides (R38)', async ({ page }) => {
  const seen = await open(page, 64)
  expect(seen.plans).toEqual([]) // nothing is asked for until a row opens
  await ticketRow(page, 212).click()
  const a = page.getByTestId('ticket-plan-a')
  const b = page.getByTestId('ticket-plan-b')
  await expect(a).toBeVisible()
  await expect(b).toBeVisible()
  await expect(page.getByText('Side A was planned first.')).toBeVisible()
  await expect(a).toContainText('Medium effort')
  await expect(b).toContainText('High effort')
  await expect(a.getByTestId('markdown-preview')).toContainText('Change the order list')
  await expect(a).toContainText('Files it named')
  await expect(a).toContainText('not merged')
  expect(seen.plans).toEqual(['/api/repos/alpha/lab/experiments/64/tickets/212'])
  await shoot(page, ['R38'], 'experiment-result', 'decided-plans-open', async () => { await expect(a).toBeVisible(); await noSideways(page) })
})

test('Per-ticket plans: a running experiment makes no request for them (R38)', async ({ page }) => {
  const seen = await withLab(page)
  await page.goto(rp('/lab/66'))
  await expect(page.getByTestId('lab-pane')).toContainText('7 of 20 tickets done')
  await expect(page.getByTestId('verdict-tickets')).toHaveCount(0)
  await expect(page.getByRole('radio')).toHaveCount(0)
  expect(seen.plans).toEqual([])
})

test('A ticket row opens and closes its two plans (R105)', async ({ page }) => {
  const seen = await open(page, 65)
  const button = ticketRow(page, 215)
  await expect(button).toHaveAttribute('aria-expanded', 'false')
  await button.click()
  await expect(button).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByTestId('ticket-plan-a')).toBeVisible()
  await expect(page.getByTestId('ticket-plan-b')).toBeVisible()
  await button.press('Enter')
  await expect(button).toHaveAttribute('aria-expanded', 'false')
  await expect(page.getByTestId('ticket-plan-a')).toHaveCount(0)
  await button.click()
  await expect(page.getByTestId('ticket-plan-a')).toBeVisible()
  expect(seen.plans).toEqual(['/api/repos/alpha/lab/experiments/65/tickets/215']) // asked once and kept
})

test('Save decision records the choice and the view becomes decided (R106)', async ({ page }) => {
  const seen = await open(page, 65)
  let body: unknown = null
  await page.route(DECIDE, async (route) => {
    body = route.request().postDataJSON()
    await json(route, { ...labDecided('clear', 'adopted', 'Ship it.', { id: 65, question: row(65).question }), warnings: [] })
  })
  const save = page.getByRole('button', { name: 'Save decision' })
  await save.click()
  await expect(page.getByText('Choose one of the three.')).toBeVisible()
  expect(seen.writes).toEqual([]) // an error and nothing sent
  await page.getByRole('radio').nth(0).check()
  await page.getByLabel('Note (optional)').fill('Ship it.')
  await save.click()
  await expect(page.getByTestId('decision-block')).toHaveAttribute('data-decision', 'adopted')
  expect(body).toEqual({ decision: 'adopted', note: 'Ship it.' })
  expect(seen.writes).toEqual(['POST /api/repos/alpha/lab/experiments/65/decide'])
  await expect(page.getByTestId('decision-choice')).toHaveText('Use high effort')
  await expect(page.getByTestId('decision-note')).toHaveText('Ship it.')
  await expect(page.getByTestId('lab-notice')).toHaveText('Decision saved.')
  await expect(page.getByRole('radio')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Save decision' })).toHaveCount(0)
})

test('docs/lab.md describes the page (R52)', () => {
  const doc = fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../docs/lab.md'), 'utf8')
  const headings = new Set(doc.split('\n').filter((l) => /^#{2,4} /.test(l)).map((l) => l.replace(/^#+ /, '')))
  for (const h of ['The list', 'Approval', 'Running', 'The result', 'A new draft']) expect(headings, h).toContain(h)
  const section = doc.slice(doc.indexOf('### The result'), doc.indexOf('### A new draft'))
  for (const word of ['Your decision', 'No verdict', 'Tickets and their plans', 'Repeat on other tickets', 'never changes a Planner setting']) expect(section, word).toContain(word)
  expect(doc.slice(doc.indexOf('### A new draft'))).toContain('/lab/new?repeat=ID')
})
