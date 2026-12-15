// Options step (#947): proposing directions, directions to edit, building with progress and cost, built (side by side on
// desktop, tabs on a phone), picked, build failed, and Options · cl-item → Approve screens (flow f3).
// The studio API is stubbed per state, so every state is exact. Screenshots (360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png and are listed in its index.json.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Locator, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const ISSUE = 947

const studio = (over: Record<string, unknown> = {}) => ({
  ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Saved searches on the board', body: '',
  budget_usd: 5, spent_usd: 1.2, remaining_usd: 3.8, paused: false, jobs: [], options: [], ...over,
})
const CLEAR = '# Saved searches\n<!-- has-ui: true -->\n\n## Goals\n- Find a ticket fast\n\n## Screens\n- **Board**: the list\n  - Empty\n'
const brief = (over: Record<string, unknown> = {}) => ({ markdown: CLEAR, has_ui: true, approved: true, comment_url: null, demos_exist: false, ...over })
const emptyPlan = { rounds: [], current: 0, picked: null, brief_changed: false, build_cap_usd: 5 }
const version = { id: 'v1', kind: 'build', from_version: null, job: 'j1', cost_usd: 1.2, summary: '', unreached: [], shots_checked: true, created_at: '2026-12-01T10:00:00Z' }
const screenOf = (screen: string, status: string) => ({ screen, status, reason: '', version: 'v1', states: [], open_items: 0 })
const gate = (over: Record<string, unknown> = {}) => ({ can_finish: true, review_version: 'v1', blockers: [], carried: 0, missing_shots: [], open_questions: 0, unapproved: [], ...over })

interface Scenario {
  studio?: Record<string, unknown>; brief?: Record<string, unknown>; plan?: unknown
  screens?: unknown[]; gate?: Record<string, unknown>; pins?: unknown[]
  /** the propose request waits for this (never answered in the test) */
  hold?: Promise<void>
}

/** Answers every studio request of the issue from `s`; anything else is a 404 (the panel under test shows its error state). */
async function stub(page: Page, s: Scenario = {}) {
  await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), (route) => {
    const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
    const json = (body: unknown) => route.fulfill({ json: body })
    if (route.request().method() === 'POST' && p === '/directions') return s.hold?.then(() => route.fulfill({ status: 500, json: { detail: 'released' } }))
    if (route.request().method() !== 'GET') return route.fulfill({ status: 405, json: { detail: 'stubbed' } })
    if (p === '') return json(studio({ ...(s.studio ?? {}) }))
    if (p === '/brief') return json(brief(s.brief))
    if (p === '/options') return json(s.plan ?? emptyPlan)
    if (p.endsWith('/screens')) return json({ screens: s.screens ?? [], version: 'v1' })
    if (p.endsWith('/finish-gate')) return json(gate(s.gate))
    if (p.endsWith('/pins')) return json(s.pins ?? [])
    if (/\/options\/[abc]$/.test(p)) return json({ id: p.slice(-1), versions: [version], building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0 })
    if (p.endsWith('/chat')) return json({ messages: [], paused: false })
    if (p.includes('/demo/')) return route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>Demo</title><main style="font:16px sans-serif;padding:24px"><h1>Saved searches</h1><p>Chips above the board</p></main>' })
    return route.fulfill({ status: 404, json: { detail: 'not stubbed' } })
  })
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


const plan3 = (picked: string | null = null) => ({
  rounds: [{
    n: 1, brief_sha: 'x', options: [
      { id: 'a', name: 'Chips above the board', direction: 'Saved searches as chips, one tap to apply', round: 1 },
      { id: 'b', name: 'Side drawer', direction: 'A drawer with the saved searches and their filters', round: 1 },
      { id: 'c', name: 'Command bar', direction: 'Type a name in one bar; the saved searches are the suggestions', round: 1 },
    ],
  }],
  current: 1, picked, brief_changed: false, build_cap_usd: 5,
})
const job = (id: string, option: string, over: Record<string, unknown> = {}) => ({
  id, kind: 'build', status: 'succeeded', model: 'claude-opus-5-5', started_at: '2026-12-01T10:00:00Z', ended_at: '2026-12-01T10:08:00Z', duration_ms: 480000,
  cost_usd: 1.2, cap_usd: 1.6, num_turns: 12, prompt_file: null, output_file: null, error: null, option, version: 'v1', phase: 'done', ...over,
})
const builtOn = (ids: string[]) => ids.map((id) => ({ id, versions: ['v1'] }))
const SCREENS = [screenOf('Board', 'approved'), screenOf('Save dialog', 'not reviewed')]
const ALL_BUILT: Scenario = {
  studio: { options: builtOn(['a', 'b', 'c']), jobs: [job('j1', 'a'), job('j2', 'b'), job('j3', 'c')] }, plan: plan3(), screens: SCREENS,
}

const SHELL = 'options'

test.describe('options step', () => {
  test.describe.configure({ mode: 'serial', timeout: 120_000 }) // the tests merge into one shots index.json; each takes four pictures per state
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R15 Options: proposing directions', async ({ page }) => {
    let release = () => {}
    await stub(page, { hold: new Promise<void>((r) => { release = r }) })
    await page.goto(rp(`/design/${ISSUE}?step=options`))
    await page.getByTestId('propose-directions').click()
    await expect(page.getByTestId('proposing-directions')).toContainText('Proposing 2 directions from the brief')
    await expect(page.getByTestId('proposing-directions')).toContainText('up to $0.50')
    await shoot(page, 'R15', SHELL, 'proposing-directions', async () => { await expect(page.getByTestId('proposing-directions')).toBeVisible() })
    release()
  })

  test('R16 Options: directions to edit', async ({ page }) => {
    await stub(page)
    await page.goto(rp(`/design/${ISSUE}?step=options`))
    await page.getByTestId('count-3').click()
    const names = ['Chips above the board', 'Side drawer', 'Command bar']
    for (const [i, n] of names.entries()) {
      await page.getByLabel(`Option ${i + 1} name`).fill(n)
      await page.getByLabel(`Option ${i + 1} direction`).fill(`Direction ${i + 1}: ${n.toLowerCase()} for the saved searches`)
    }
    await expect(page.getByTestId('build-options')).toHaveText(/Build 3 options/)
    await expect(page.getByTestId('build-options')).toBeEnabled()
    await shoot(page, 'R16', SHELL, 'directions-to-edit', async () => { await expect(page.getByTestId('options-setup')).toBeVisible() })
  })

  test('R17 Options: building with progress and cost', async ({ page }) => {
    await stub(page, {
      studio: { options: builtOn(['a']), jobs: [job('j1', 'a'), job('j2', 'b', { status: 'running', phase: 'screenshots', cost_usd: 0.9, ended_at: null, duration_ms: null })], spent_usd: 2.1, remaining_usd: 2.9 },
      plan: plan3(), screens: SCREENS,
    })
    await page.goto(rp(`/design/${ISSUE}?step=build`))
    await expect(page.getByTestId('option-status-a')).toHaveText('Built')
    await expect(page.getByTestId('option-status-b')).toHaveText('Building')
    await expect(page.getByTestId('option-status-c')).toHaveText('Waiting')
    await expect(page.getByTestId('build-progress-b')).toContainText('$0.90 of $1.60')
    await expect(page.getByTestId('build-totals')).toContainText('Cost so far')
    await shoot(page, 'R17', SHELL, 'building-with-progress-and-cost', async () => { await expect(page.getByTestId('option-cards')).toBeVisible() })
  })

  test('R18 Options: built, side by side on desktop and tabs on a phone', async ({ page }) => {
    await stub(page, ALL_BUILT)
    await page.goto(rp(`/design/${ISSUE}?step=build`))
    await shoot(page, 'R18', SHELL, 'built', async () => {
      const wide = (page.viewportSize()?.width ?? 0) >= 768
      await expect(page.getByTestId('option-cards')).toBeVisible()
      for (const id of ['a', 'b', 'c']) await expect(page.getByTestId(`option-card-${id}`)).toBeVisible({ visible: wide || id === 'a' })
      await expect(page.getByTestId('tab-b')).toBeVisible({ visible: !wide })
    })
    await page.setViewportSize({ width: 360, height: 780 })
    await page.getByTestId('tab-b').click()
    await expect(page.getByTestId('option-card-b')).toBeVisible()
    await expect(page.getByTestId('option-card-a')).toBeHidden()
  })

  test('R19 Options: picked', async ({ page }) => {
    await stub(page, { ...ALL_BUILT, plan: plan3('b') })
    await page.goto(rp(`/design/${ISSUE}?step=build`))
    await expect(page.getByTestId('option-picked-b')).toBeVisible()
    await expect(page.getByTestId('option-refine')).toBeVisible()
    await shoot(page, 'R19', SHELL, 'picked', async () => {
      await page.getByTestId('tab-b').isVisible().then((v) => (v ? page.getByTestId('tab-b').click() : undefined))
      await expect(page.getByTestId('option-card-b')).toBeVisible()
    })
    await page.getByTestId('option-refine').click()
    await expect(page).toHaveURL(/step=refine/)
  })

  test('R20 Options: build failed with the next action', async ({ page }) => {
    await stub(page, {
      studio: { options: builtOn(['a', 'b']), jobs: [job('j1', 'a'), job('j2', 'b'), job('j3', 'c', { status: 'failed', phase: 'failed', error: 'the demo had no index.html', cost_usd: 0.4, cap_usd: 1.6 })] },
      plan: plan3(), screens: SCREENS,
    })
    await page.goto(rp(`/design/${ISSUE}?step=build`))
    await shoot(page, 'R20', SHELL, 'build-failed', async () => {
      if (await page.getByTestId('tab-c').isVisible()) await page.getByTestId('tab-c').click()
      await expect(page.getByTestId('option-card-c')).toContainText('No demo: the build stopped')
      await expect(page.getByTestId('option-card-c')).toContainText('the demo had no index.html')
      await expect(page.getByTestId('option-retry-c')).toContainText('Retry · ~$1.60')
    })
    await expect(page.getByTestId('next-title')).toContainText('Pick one of the 2 built options')
    await expect(page.getByTestId('next-action')).toContainText('retry the failed option')
    await page.setViewportSize({ width: 1280, height: 860 })
    await expect(page.getByTestId('option-pick-a')).toBeEnabled()
  })

  test('R79 Options · cl-item → Approve screens', async ({ page }) => {
    await stub(page, { ...ALL_BUILT, plan: plan3('b') }) // Approve needs a picked option
    await page.setViewportSize({ width: 1280, height: 860 })
    await page.goto(rp(`/design/${ISSUE}?step=options`))
    await expect(page.getByTestId('option-cards')).toBeVisible()
    await page.locator('a[data-action="nav"].cl-item', { hasText: 'Screens approved' }).click()
    await expect(page).toHaveURL(/step=approve/)
    await expect(page.getByTestId('approve-grid')).toBeVisible()
  })
})
