// The chat dock (#949): one dock on the studio page and the focus view. The studio API is stubbed per state; screenshots (360 and
// desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png and are listed in its index.json.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Locator, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const ISSUE = 949
const SCREEN = 'chat-dock'

const OPEN_Q = '# Saved searches\n<!-- has-ui: true -->\n\n## Goals\n- Find a ticket fast\n\n## Screens\n- **Board**: the list\n  - Empty\n\n## Open questions\n- Who may edit a saved search?\n'
const plan = {
  rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Chips above the board', direction: 'Saved searches as chips', round: 1 }] }],
  current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5,
}
const version = { id: 'v1', kind: 'build', from_version: null, job: 'j1', cost_usd: 1.2, summary: '', unreached: [], shots_checked: true, created_at: '2026-12-01T10:00:00Z' }
const msg = (id: string, role: string, text: string, extra: Record<string, unknown> = {}) => ({ id, role, text, ...extra })
const SUGGESTION = { text: 'Board / phone: chips scroll sideways with a fade on the right edge.', screen: 'Board', state: 'phone' }

interface Scenario { built?: boolean; approved?: boolean; messages?: unknown[]; hold?: Promise<void>; reply?: unknown[] }

async function stub(page: Page, s: Scenario = {}) {
  let messages = s.messages ?? []
  await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), async (route) => {
    const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
    const json = (body: unknown) => route.fulfill({ json: body })
    if (p.endsWith('/chat') && route.request().method() === 'POST') {
      await s.hold
      messages = [...messages, ...(s.reply ?? [])]
      return json({ messages, paused: false })
    }
    if (route.request().method() !== 'GET') return route.fulfill({ status: 405, json: { detail: 'stubbed' } })
    if (p === '') {
      return json({
        ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Saved searches', body: '', budget_usd: 5, spent_usd: 1.2,
        remaining_usd: 3.8, paused: false, jobs: [], options: s.built ? [{ id: 'a', versions: ['v1'] }] : [],
      })
    }
    if (p === '/brief') return json({ markdown: OPEN_Q, has_ui: true, approved: s.approved ?? false, comment_url: null, demos_exist: false })
    if (p === '/options') return json(s.built ? plan : { ...plan, rounds: [], current: 0, picked: null })
    if (p.endsWith('/screens')) return json({ screens: [], version: 'v1' })
    if (p.endsWith('/finish-gate')) return json({ can_finish: false, review_version: 'v1', blockers: [], carried: 0, missing_shots: [], open_questions: 1, unapproved: [] })
    if (p.endsWith('/pins')) return json([])
    if (p.endsWith('/chat')) return json({ messages, paused: false })
    if (/\/options\/a$/.test(p)) return json({ id: 'a', versions: [version], building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0 })
    if (p.includes('/demo/')) return route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>Demo</title><main><h1>Saved searches</h1></main>' })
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

/** The page as it is now: 360 and desktop, light and dark. `before` runs after each resize (a phone needs its sheet opened). */
async function shoot(page: Page, requirement: string, state: string, ready: (viewport: string) => Promise<void>, only?: readonly string[]) {
  for (const v of VIEWPORTS) {
    if (only && !only.includes(v.name)) continue
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await ready(v.name)
      if (v.name === '360') expect(await noHorizontalScroll(page), 'no sideways scroll at 360 px').toBe(true)
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${SCREEN}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file) })
      record({ requirement, screen: SCREEN, state, viewport: v.name, theme, file })
    }
  }
}

/** On a phone the dock is behind a button: open its sheet; on a desktop it is already there. */
const dockOf = async (page: Page, viewport: string): Promise<Locator> => {
  if (viewport === '360') {
    if (!(await page.getByTestId('chat-dock-sheet').isVisible())) await page.getByTestId('chat-fab').click()
    return page.getByTestId('chat-dock-sheet')
  }
  return page.getByTestId('chat-dock')
}

test.describe('chat dock', () => {
  test.describe.configure({ mode: 'serial', timeout: 120_000 })
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => { try { window.localStorage.removeItem('mifal.design.chatCollapsed') } catch { /* blocked */ } })
  })

  test('R29 empty, with example prompts', async ({ page }) => {
    await stub(page, { built: true, approved: true })
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('chat-dock')).toBeVisible()
    await expect(page.getByTestId('chat-empty')).toContainText('Ask about this step')
    await expect(page.getByTestId('chat-prompt').first()).toBeEnabled()
    await shoot(page, 'R29', 'empty-with-example-prompts', async (v) => { await expect((await dockOf(page, v)).getByTestId('chat-prompt').first()).toBeVisible() })
  })

  test('R30 answering', async ({ page }) => {
    let release!: () => void
    const hold = new Promise<void>((r) => { release = r })
    await stub(page, { built: true, approved: true, hold, reply: [msg('m1', 'user', 'Why?'), msg('m2', 'assistant', 'Because.')] })
    await page.goto(rp(`/design/${ISSUE}`))
    await page.getByTestId('chat-input').fill('Why is the active chip hard to see?')
    await page.getByTestId('chat-send').click()
    await expect(page.getByTestId('chat-sending')).toBeVisible()
    await shoot(page, 'R30', 'answering', async (v) => {
      const d = await dockOf(page, v)
      if (v === '360' && !(await d.getByTestId('chat-sending').isVisible())) await d.getByTestId('chat-input').fill('Why is the active chip hard to see?')
    }, ['desktop'])
    release()
    await expect(page.getByTestId('chat-m2')).toBeVisible()
  })

  test('R30 answering, on a phone', async ({ page }) => {
    let release!: () => void
    const hold = new Promise<void>((r) => { release = r })
    await stub(page, { built: true, approved: true, hold, reply: [msg('m1', 'user', 'Why?'), msg('m2', 'assistant', 'Because.')] })
    await page.setViewportSize({ width: 360, height: 780 })
    await page.goto(rp(`/design/${ISSUE}`))
    await page.getByTestId('chat-fab').click()
    await page.getByTestId('chat-input').fill('Why is the active chip hard to see?')
    await page.getByTestId('chat-send').click()
    await expect(page.getByTestId('chat-sending')).toBeVisible()
    await shoot(page, 'R30', 'answering', async () => { await expect(page.getByTestId('chat-sending')).toBeVisible() }, ['360'])
    release()
    await expect(page.getByTestId('chat-m2')).toBeVisible()
  })

  test('R31 answer with a suggested change', async ({ page }) => {
    await stub(page, {
      built: true, approved: true,
      messages: [msg('m1', 'user', 'Can the chips scroll on a phone?'), msg('m2', 'assistant', 'Yes: a horizontal scroll keeps them on one line.', { suggestions: [SUGGESTION] })],
    })
    await page.goto(rp(`/design/${ISSUE}`))
    await shoot(page, 'R31', 'answer-with-suggested-change', async (v) => {
      const d = await dockOf(page, v)
      await expect(d.getByTestId('suggestion-m2-0')).toContainText('Suggested change')
      await expect(d.getByTestId('suggestion-add-m2-0')).toBeVisible()
    })
  })

  test('R32 collapsed to a tab (desktop)', async ({ page }) => {
    await stub(page, { built: true, approved: true })
    await page.setViewportSize({ width: 1280, height: 860 })
    await page.goto(rp(`/design/${ISSUE}`))
    await page.getByTestId('chat-collapse').click()
    await expect(page.getByTestId('chat-tab')).toHaveAttribute('aria-expanded', 'false')
    await shoot(page, 'R32', 'collapsed-to-a-tab', async () => { await expect(page.getByTestId('chat-tab')).toBeVisible() }, ['desktop'])
  })

  test('R33 bottom sheet (phone)', async ({ page }) => {
    await stub(page, { built: true, approved: true })
    await page.setViewportSize({ width: 360, height: 780 })
    await page.goto(rp(`/design/${ISSUE}`))
    await page.getByTestId('chat-fab').click()
    await expect(page.getByRole('dialog', { name: 'Chat' })).toBeVisible()
    await shoot(page, 'R33', 'bottom-sheet', async () => { await expect(page.getByRole('dialog', { name: 'Chat' })).toBeVisible() }, ['360'])
  })

  test('R69 a right-side panel open by default, collapsible to a tab, on the studio and the focus view; a sheet on a phone', async ({ page }) => {
    await stub(page, { built: true, approved: true })
    await page.setViewportSize({ width: 1280, height: 860 })
    for (const route of [`/design/${ISSUE}`, `/design/${ISSUE}/view`]) {
      await page.goto(rp(route))
      const dock = page.locator('[data-chat-dock]')
      await expect(dock).toBeVisible()
      const box = await dock.boundingBox()
      expect(box!.x, 'on the right half').toBeGreaterThan(640)
      await page.getByTestId('chat-collapse').click()
      await expect(dock).toHaveCount(0)
      await page.getByTestId('chat-tab').click()
      await expect(dock).toBeVisible()
    }
    await page.setViewportSize({ width: 360, height: 780 })
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('chat-fab')).toBeVisible()
    await expect(page.locator('[data-chat-dock]')).toHaveCount(0)
    await page.goto(rp(`/design/${ISSUE}/view`))
    await expect(page.getByTestId('sheet-handle')).toBeVisible()
  })

  test('R81 Chat dock · cl-item → Brief', async ({ page }) => {
    await stub(page, { built: true, approved: true })
    await page.setViewportSize({ width: 1280, height: 860 })
    await page.goto(rp(`/design/${ISSUE}?step=refine`))
    await expect(page.getByTestId('chat-dock')).toBeVisible()
    // not the logo, which is also a data-action="nav" link and opens Ideas
    await page.locator('a.cl-item[data-action="nav"]').filter({ hasText: /open question/i }).click()
    await expect(page).toHaveURL(/step=brief/)
    await expect(page.getByTestId('brief-panel')).toBeVisible()
    await expect(page.getByRole('region', { name: 'Open questions' })).toBeVisible()
    await expect(page.getByTestId('chat-dock')).toBeVisible()
  })
})
