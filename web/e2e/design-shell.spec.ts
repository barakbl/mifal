// Studio shell (#945): the step bar, the one next action, the always-visible Finish checklist, the budget and the phone layout.
// The studio API is stubbed per state, so every state is exact; the panels inside the steps have their own specs
// (design-studio.spec.ts runs the whole studio against the fake agent). Screenshots (360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png and are listed in its index.json.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Locator, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const ISSUE = 950

const studio = (over: Record<string, unknown> = {}) => ({
  ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Saved searches on the board', body: '',
  budget_usd: 5, spent_usd: 1.2, remaining_usd: 3.8, paused: false, jobs: [], options: [], ...over,
})
const OPEN_Q = '# Saved searches\n<!-- has-ui: true -->\n\n## Goals\n- Find a ticket fast\n\n## Screens\n- **Board**: the list\n  - Empty\n\n## Open questions\n- Who may edit a saved search?\n'
const CLEAR = '# Saved searches\n<!-- has-ui: true -->\n\n## Goals\n- Find a ticket fast\n\n## Screens\n- **Board**: the list\n  - Empty\n'
const brief = (over: Record<string, unknown> = {}) => ({ markdown: CLEAR, has_ui: true, approved: true, comment_url: null, demos_exist: false, ...over })
const emptyPlan = { rounds: [], current: 0, picked: null, brief_changed: false, build_cap_usd: 5 }
const builtPlan = {
  rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Chips above the board', direction: 'Saved searches as chips, one tap to apply', round: 1 }] }],
  current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5,
}
const version = { id: 'v1', kind: 'build', from_version: null, job: 'j1', cost_usd: 1.2, summary: '', unreached: [], shots_checked: true, created_at: '2026-12-01T10:00:00Z' }
const built = { options: [{ id: 'a', versions: ['v1'] }] }
const screenOf = (screen: string, status: string) => ({ screen, status, reason: '', version: 'v1', states: [], open_items: 0 })
const gate = (over: Record<string, unknown> = {}) => ({ can_finish: true, review_version: 'v1', blockers: [], carried: 0, missing_shots: [], open_questions: 0, unapproved: [], ...over })
const pin = (id: string, status = 'approved') => ({ id, selector: '#main', rx: 0.5, ry: 0.5, text: `Change ${id}`, status, reason: '', created_at: '', source: 'you' })
const runningJob = { id: 'j2', kind: 'build', status: 'running', model: 'claude-opus-5-5', started_at: '2026-12-01T10:00:00Z', ended_at: null, duration_ms: null, cost_usd: 0.9, cap_usd: 5, num_turns: 4, prompt_file: null, output_file: null, error: null, option: 'a', version: 'v1' }

interface Scenario {
  studio?: Record<string, unknown>; brief?: Record<string, unknown>; plan?: unknown
  screens?: unknown[]; gate?: Record<string, unknown>; pins?: unknown[]
}

/** Answers every studio request of the issue from `s`; anything else is a 404 (the panel under test shows its error state). */
async function stub(page: Page, s: Scenario = {}) {
  await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), (route) => {
    const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
    const json = (body: unknown) => route.fulfill({ json: body })
    if (route.request().method() !== 'GET') return route.fulfill({ status: 405, json: { detail: 'stubbed' } })
    if (p === '') return json(studio({ ...(s.studio ?? {}) }))
    if (p === '/brief') return json(brief(s.brief))
    if (p === '/options') return json(s.plan ?? emptyPlan)
    if (p.endsWith('/screens')) return json({ screens: s.screens ?? [], version: 'v1' })
    if (p.endsWith('/finish-gate')) return json(gate(s.gate))
    if (p.endsWith('/pins')) return json(s.pins ?? [])
    if (/\/options\/a$/.test(p)) return json({ id: 'a', versions: [version], building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0 })
    if (p.endsWith('/chat')) return json({ messages: [], paused: false })
    if (p.includes('/demo/')) return route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>Demo</title><main style="font:16px sans-serif;padding:24px"><h1>Saved searches</h1><p>Chips above the board</p></main>' })
    return route.fulfill({ status: 404, json: { detail: 'not stubbed' } })
  })
}

const BUILT: Scenario = {
  studio: built, plan: builtPlan,
  screens: [screenOf('Board', 'approved'), screenOf('Save dialog', 'approved')],
}

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((x) => x.file !== shot.file || x.requirement !== shot.requirement), shot]
  fs.mkdirSync(SHOTS, { recursive: true })
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

/** The page as it is now: 360 and desktop, light and dark. */
async function shoot(page: Page, requirement: string, screen: string, state: string, ready: () => Promise<void>, target?: Locator) {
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
      if (target) await target.screenshot({ path: path.join(SHOTS, file) })
      else await page.screenshot({ path: path.join(SHOTS, file), fullPage: true })
      record({ requirement, screen, state, viewport: v.name, theme, file })
    }
  }
}

const SHELL = 'studio-shell-with-stepper'

/** On a phone the checklist is folded under its title; open it (on desktop it is always open). */
async function openChecklist(page: Page) {
  const list = page.getByTestId('finish-checklist').locator('ul')
  if (!(await list.isVisible())) await page.getByTestId('finish-checklist').getByRole('button').click()
  await expect(list).toBeVisible()
}

test.describe('studio shell', () => {
  test.describe.configure({ mode: 'serial', timeout: 120_000 }) // the tests merge into one shots index.json; each takes four pictures per state
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R2 R56 step current, with the one next action', async ({ page }) => {
    await stub(page, { brief: { approved: false, markdown: OPEN_Q } })
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('step-brief')).toHaveAttribute('aria-current', 'step')
    await expect(page.getByTestId('step-brief')).toHaveAttribute('data-state', 'current')
    await expect(page.getByTestId('next-title')).toHaveText('Approve the brief')
    await shoot(page, 'R2', SHELL, 'step-current', async () => { await expect(page.getByTestId('studio-stepper')).toBeVisible() })
    await shoot(page, 'R56', SHELL, 'current-step-and-next-action', async () => { await expect(page.getByTestId('next-action')).toBeVisible() })
  })

  test('R1 R72 R73 a step not started says what unlocks it, and every step has guidance', async ({ page }) => {
    await stub(page, { brief: { approved: false, markdown: OPEN_Q } })
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('step-build')).toHaveAttribute('data-state', 'not-started')
    await expect(page.getByTestId('step-guide')).toContainText('Read the brief')
    await page.getByTestId('step-build').click({ force: true }) // aria-disabled: a tap says why
    await expect(page.getByTestId('step-why')).toHaveText('Plan the options first.')
    await expect(page.getByTestId('step-brief')).toHaveAttribute('aria-current', 'step') // it did not open
    await shoot(page, 'R1', SHELL, 'step-not-started', async () => { await expect(page.getByTestId('step-why')).toBeVisible() })
  })

  test('R3 R5 R66 step done, and a jump back to it', async ({ page }) => {
    await stub(page)
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('step-brief')).toHaveAttribute('data-state', 'done')
    await expect(page.getByTestId('step-options')).toHaveAttribute('aria-current', 'step')
    await expect(page.getByTestId('options-setup')).toBeVisible()
    await shoot(page, 'R3', SHELL, 'step-done', async () => { await expect(page.getByTestId('step-brief')).toHaveAttribute('data-state', 'done') })
    await page.getByTestId('step-brief').click()
    await expect(page).toHaveURL(/step=brief/)
    await expect(page.getByTestId('brief-panel')).toBeVisible()
    await expect(page.getByTestId('options-setup')).toHaveCount(0)
    await shoot(page, 'R5', SHELL, 'jump-back-to-a-done-step', async () => { await expect(page.getByTestId('brief-panel')).toBeVisible() })
  })

  test('R4 R57 R44 something missing, with a count, in the bar and the checklist', async ({ page }) => {
    await stub(page, {
      ...BUILT, brief: { markdown: OPEN_Q }, screens: [screenOf('Board', 'approved'), screenOf('Save dialog', 'not reviewed'), screenOf('Empty board', 'has open items')],
      gate: { can_finish: false, missing_shots: [{ screen: 'Save dialog', state: 'error', why: 'not reached' }], open_questions: 1, unapproved: ['Save dialog', 'Empty board'] },
      pins: [pin('p1'), pin('p2', 'proposed'), pin('p3', 'applied')],
    })
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('step-missing-brief')).toHaveText('1')
    await expect(page.getByTestId('cl-questions')).toContainText('1 open question')
    await expect(page.getByTestId('cl-screens')).toContainText('Screens approved 1/3')
    await expect(page.getByTestId('cl-shots')).toContainText('1 state with no screenshot')
    await expect(page.getByTestId('cl-changes')).toContainText('2 open changes')
    await shoot(page, 'R4', SHELL, 'step-has-something-missing', async () => { await expect(page.getByTestId('step-missing-brief')).toBeVisible() })
    await shoot(page, 'R44', 'finish-checklist', 'some-missing', async () => { await openChecklist(page); await expect(page.getByTestId('checklist-count')).toHaveText('4') })
    await shoot(page, 'R57', 'finish-checklist', 'what-is-missing', async () => { await openChecklist(page); await expect(page.getByTestId('cl-changes')).toBeVisible() })
  })

  test('R77 Studio shell with stepper · cl-item → Brief', async ({ page }) => {
    await stub(page, { brief: { markdown: OPEN_Q } })
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('options-setup')).toBeVisible()
    await page.locator('a[data-action="nav"].cl-item').first().click()
    await expect(page).toHaveURL(/step=brief/)
    await expect(page.getByTestId('brief-panel')).toBeVisible()
    await page.locator('a[data-action="nav"].cl-item', { hasText: 'open question' }).click()
    await expect(page.getByTestId('open-questions')).toBeInViewport()
  })

  test('R6 phone layout: the bar scrolls inside itself, the checklist folds', async ({ page }) => {
    await stub(page, { ...BUILT, brief: { markdown: OPEN_Q } })
    await page.setViewportSize({ width: 360, height: 780 })
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('step-counter')).toBeVisible()
    await expect(page.getByTestId('finish-checklist').locator('a.cl-item').first()).toBeHidden() // folded until opened
    await openChecklist(page)
    await expect(page.getByTestId('cl-questions')).toBeVisible()
    await shoot(page, 'R6', SHELL, 'phone-layout', async () => { await expect(page.getByTestId('studio-stepper')).toBeVisible() })
  })

  test('R43 Finish checklist: all done', async ({ page }) => {
    await stub(page, BUILT)
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('step-finish')).toHaveAttribute('data-state', 'current')
    await shoot(page, 'R43', 'finish-checklist', 'all-done', async () => {
      await openChecklist(page)
      await expect(page.getByTestId('checklist-ready')).toBeVisible()
    })
  })

  test('R49 budget near the cap', async ({ page }) => {
    await stub(page, { studio: { spent_usd: 4.3, remaining_usd: 0.7 } })
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('design-near-cap')).toContainText('Nearly at the cap')
    await shoot(page, 'R49', 'budget', 'near-the-cap', async () => { await expect(page.getByTestId('design-near-cap')).toBeVisible() })
  })

  test('R50 budget paused at the cap, with Raise budget', async ({ page }) => {
    await stub(page, { studio: { spent_usd: 5, remaining_usd: 0, paused: true } })
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('design-paused')).toBeVisible()
    await shoot(page, 'R50', 'budget', 'paused-at-the-cap', async () => {
      const raise = (await page.viewportSize())!.width < 768 ? page.getByTestId('raise-budget-inline') : page.getByTestId('raise-budget')
      await expect(raise).toBeVisible()
    })
  })

  test('R59 R60 R61 R62 a build job runs against the budget, and the hosted panels', async ({ page }) => {
    await stub(page, { ...BUILT, studio: { ...built, jobs: [runningJob], spent_usd: 2.1, remaining_usd: 2.9 } })
    await page.goto(rp(`/design/${ISSUE}?step=refine`))
    await expect(page.getByTestId('design-budget')).toContainText('of $5.00')
    await expect(page.getByTestId('next-title')).toContainText('Wait')
    await expect(page.getByTestId('budget-live')).toContainText('steps')
    await shoot(page, 'R59', 'budget', 'job-running-against-the-budget', async () => { await expect(page.getByTestId('design-budget')).toBeVisible() })
    await shoot(page, 'R60', 'refine', 'option-directions-and-build', async () => { await expect(page.getByTestId('option-cards')).toBeVisible() })
    // Refine is locked while a job runs: the Canvas panels are shown once it is idle
    await stub(page, BUILT)
    await page.goto(rp(`/design/${ISSUE}?step=refine`))
    await shoot(page, 'R61', 'refine', 'changes-list', async () => { await expect(page.getByTestId('changes-panel')).toBeVisible() })
    await shoot(page, 'R62', 'refine', 'versions', async () => { await expect(page.getByTestId('version-select')).toBeVisible() })
  })
})
