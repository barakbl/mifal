// A change on a screen that is written differently or is on no screen of the brief, and Apply on approved screens (#1412): the
// "Reopen them and apply?" sheet, the "Not on a known screen" change with its screen select, and the box above the Approve cards.
// The studio API is stubbed per state. Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/
// <viewport>-<theme>.png and are listed in its index.json. Nothing here waits on a timer: every step awaits what it shows.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const ISSUE = 1412
const T0 = '2026-12-24T10:00:00Z'

const BRIEF = '# Experiments\n<!-- has-ui: true -->\n\n## Goals\n- See a running experiment\n\n## Screens\n- **Experiment running**: the live view\n  - Default\n- **Experiment results and the long comparison of every variant**: the table\n  - Default\n- **Experiment settings**: the form\n'
const plan = {
  rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Live view', direction: 'A live view of a running experiment', round: 1 }] }],
  current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5,
}
const version = (id: string) => ({ id, kind: 'build', from_version: null, job: 'j1', cost_usd: 1.2, summary: '', unreached: [], shots_checked: true, created_at: T0 })
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const NAMES = ['Experiment running', 'Experiment results and the long comparison of every variant', 'Experiment settings']
const screenOf = (screen: string, status: string) => ({
  screen, status, reason: '', version: 'v1', open_items: 0, states: [{ state: 'Default', file: `${screen}.png`, reached: true, override: '' }],
})
const pin = (id: string, text: string, over: Record<string, unknown> = {}) => ({
  id, selector: '#x', rx: 0.5, ry: 0.5, text, status: 'approved', reason: '', created_at: T0, source: 'ux', severity: 'should_fix',
  screen: 'Experiment running', state: 'Default', viewport: 'desktop', version: 'v1', screen_unknown: false, ...over,
})
const FROZEN = [
  pin('c-1', 'The stop button needs a label that says what it stops.'),
  pin('c-2', 'Show the elapsed time next to the status.', { screen: NAMES[1] }),
]
const UNKNOWN = pin('c-3', 'The variant colours are the same in dark mode.', { status: 'proposed', screen: 'experiment-runing-view', screen_unknown: true, state: '' })

async function stub(page: Page, o: { pins: unknown[]; screens: unknown[]; applied?: Record<string, unknown>[]; patched?: Record<string, unknown>[] }) {
  await page.route(/\/screenshots\//, (route) => route.fulfill({ contentType: 'image/png', body: PNG }))
  await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), async (route) => {
    const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
    const json = (body: unknown, status = 200) => route.fulfill({ status, json: body })
    const method = route.request().method()
    if (method === 'POST' && p.endsWith('/apply')) {
      const body = route.request().postDataJSON() as Record<string, unknown>
      o.applied?.push(body)
      if (Array.isArray(body.reopen) && body.reopen.length > 0) return json({ id: 'j4', kind: 'apply', status: 'running' }, 202)
      return json({ detail: 'c-1 is about Experiment running, which is approved: reopen the screen first', reason: 'screen_frozen', screens: [NAMES[0], NAMES[1]] }, 409)
    }
    if (method === 'PATCH') {
      o.patched?.push(route.request().postDataJSON() as Record<string, unknown>)
      return json({ ...UNKNOWN, screen: NAMES[0], screen_unknown: false })
    }
    if (method !== 'GET') return json({}, 202)
    if (p === '') {
      return json({
        ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Experiments', body: '', budget_usd: 5, spent_usd: 1.2, remaining_usd: 3.8,
        paused: false, jobs: [], options: [{ id: 'a', versions: ['v1'] }],
      })
    }
    if (p === '/brief') return json({ markdown: BRIEF, has_ui: true, approved: true, comment_url: null, demos_exist: true })
    if (p === '/options') return json(plan)
    if (p.endsWith('/screens')) return json({ screens: o.screens, version: 'v1' })
    if (p.endsWith('/finish-gate')) return json({ can_finish: false, review_version: 'v1', blockers: [], carried: 0, missing_shots: [], open_questions: 0, unapproved: [] })
    if (p.endsWith('/pins')) return json(o.pins)
    if (p.endsWith('/review')) return json({ review: null, findings: [], gate: { can_finish: false, review_version: null, blockers: [] }, shots: { status: 'ok', error: '', shots: [], made_at: T0 }, auto: true })
    if (p.endsWith('/screenshots')) return json({ status: 'ok', error: '', shots: [], made_at: T0 })
    if (/\/options\/a$/.test(p)) return json({ id: 'a', versions: [version('v1')], building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0 })
    if (p.endsWith('/chat')) return json({ messages: [], paused: false })
    if (p.includes('/demo/')) return route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>Demo</title><main style="font:16px sans-serif;padding:24px"><h1>Experiment</h1></main>' })
    return route.fulfill({ status: 404, json: { detail: 'not stubbed' } })
  })
}

function record(entry: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof entry)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((x) => x.file !== entry.file || x.requirement !== entry.requirement), entry]
  fs.mkdirSync(SHOTS, { recursive: true })
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

/** The page as it is now: 360 and desktop, light and dark. */
async function shoot(page: Page, requirement: string, screen: string, state: string, ready: () => Promise<void>, fullPage = true) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await ready()
      if (v.name === '360') expect(await noHorizontalScroll(page), 'no sideways scroll at 360 px').toBe(true)
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file), fullPage })
      record({ requirement, screen, state, viewport: v.name, theme, file })
    }
  }
}

const APPROVED = NAMES.map((n) => screenOf(n, 'approved'))
const REFINE = `/design/${ISSUE}?step=refine`

test.describe('screen names and reopen-and-apply', () => {
  test.describe.configure({ mode: 'serial', timeout: 180_000 }) // the tests merge into one shots index.json; each takes four pictures per state
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('Apply on approved screens asks first, and Reopen and apply sends them', async ({ page }) => {
    const applied: Record<string, unknown>[] = []
    await stub(page, { pins: FROZEN, screens: APPROVED, applied })
    await page.goto(rp(REFINE))
    await page.getByTestId('apply-changes').click()
    const sheet = page.getByTestId('reopen-apply')
    await expect(sheet).toContainText('These changes are about 2 approved screens. Reopen them and apply?')
    await expect(page.getByTestId('reopen-apply-screens')).toContainText('Experiment results and the long comparison of every variant')
    await shoot(page, 'R2', 'reopen-apply', 'two-approved-screens', async () => { await expect(sheet).toBeVisible() }, false)
    await page.getByTestId('reopen-apply-cancel').click()
    await expect(sheet).toHaveCount(0)
    expect(applied).toEqual([{ version: 'v1' }]) // cancel started nothing
    await page.getByTestId('apply-changes').click()
    await page.getByTestId('reopen-apply-confirm').click()
    await expect(sheet).toHaveCount(0)
    expect(applied[2]).toEqual({ version: 'v1', reopen: [NAMES[0], NAMES[1]] })
  })

  test('A change on no known screen says so and can be given a screen', async ({ page }) => {
    const patched: Record<string, unknown>[] = []
    await stub(page, { pins: [...FROZEN, UNKNOWN], screens: APPROVED, patched })
    await page.goto(rp(REFINE))
    const card = page.getByTestId('pin-unknown-c-3')
    await expect(card).toContainText('Not on a known screen')
    await expect(card).toContainText('experiment-runing-view')
    await shoot(page, 'R5', 'changes-list', 'not-on-a-known-screen', async () => { await expect(card).toBeVisible() })
    await page.getByTestId('choose-screen-c-3').selectOption(NAMES[0])
    await expect.poll(() => patched).toEqual([{ screen: NAMES[0] }])
  })

  test('The Approve step lists the changes on no known screen above the cards', async ({ page }) => {
    const patched: Record<string, unknown>[] = []
    await stub(page, { pins: [UNKNOWN], screens: APPROVED, patched })
    await page.goto(rp(`/design/${ISSUE}?step=approve`))
    const box = page.getByTestId('unknown-screen-changes')
    await expect(box).toContainText('1 open change is not on a known screen')
    await shoot(page, 'R5', 'approve-screens', 'changes-on-no-known-screen', async () => { await expect(box).toBeVisible() })
    await page.getByTestId('unknown-choose-c-3').selectOption(NAMES[2])
    await expect.poll(() => patched).toEqual([{ screen: NAMES[2] }])
  })
  test('The Approve step asks to reopen too, and sends the screens on Reopen and apply', async ({ page }) => {
    const applied: Record<string, unknown>[] = []
    const waiting = APPROVED.map((x, i) => (i === 0 ? { ...x, status: 'has open items', open_items: 1, approved_items: 1 } : x))
    await stub(page, { pins: FROZEN, screens: waiting, applied })
    await page.goto(rp(`/design/${ISSUE}?step=approve`))
    await page.getByTestId('apply-first-button').click()
    const sheet = page.getByTestId('reopen-apply')
    await expect(sheet).toContainText('These changes are about 2 approved screens. Reopen them and apply?')
    await shoot(page, 'R4', 'approve-screens', 'reopen-apply', async () => { await expect(sheet).toBeVisible() }, false)
    await page.getByTestId('reopen-apply-confirm').click()
    await expect(sheet).toHaveCount(0)
    expect(applied[1]).toEqual({ version: 'v1', reopen: [NAMES[0], NAMES[1]] })
  })
})
