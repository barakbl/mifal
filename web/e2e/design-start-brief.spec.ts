// Start and Brief steps (#946). The studio API is stubbed with a small stateful brief, so every state is exact.
// Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png and are
// listed in its index.json; a test per requirement. Nothing here waits on a timer: every step awaits what it shows.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const ISSUE = 946
const IDEA = 'Let people save the current board filter as a named search and switch between saved searches from the board header.'

const studio = (over: Record<string, unknown> = {}) => ({
  ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Saved searches on the board', body: '',
  budget_usd: 5, spent_usd: 0.2, remaining_usd: 4.8, paused: false, jobs: [], options: [], ...over,
})
const BRIEF = '# Saved searches on the board\n<!-- has-ui: true -->\n\n## Goals\n- Find a ticket fast\n\n## Screens\n- **Board**: the list\n  - Empty\n\n## Open questions\n- Who may edit a saved search?\n- How many can one person keep?\n'
const plan = { rounds: [], current: 0, picked: null, brief_changed: false, build_cap_usd: 5 }
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const shot = (state: string, file: string) => ({ state, file, reached: true, override: '' })
const version = { id: 'v1', kind: 'build', from_version: null, job: 'j1', cost_usd: 1, summary: '', unreached: [], shots_checked: true, created_at: '2026-12-01T10:00:00Z' }

interface Scenario { markdown?: string; approved?: boolean; body?: string; built?: boolean }

/** Answers every studio request of the issue; the brief is kept in memory, and saving, approving and answering change it. */
async function stub(page: Page, s: Scenario = {}) {
  let brief = { markdown: s.markdown ?? '', has_ui: true, approved: s.approved ?? false, comment_url: null, demos_exist: false }
  await page.route(/\/screenshots\//, (route) => route.fulfill({ contentType: 'image/png', body: PNG }))
  await page.route(/\/api\/repos\/alpha\/grill\/finish$/, (route) => route.fulfill({
    json: {
      summary: '', suggestions: [], proposal_draft: null, proposal_graph: null,
      brief: { title: 'Saved searches on the board', goals: ['Find a ticket fast'], users: [], screens: [{ name: 'Board', purpose: 'the list', states: ['Empty'] }], data_shown: [], constraints: [], out_of_scope: [], open_questions: ['Who may edit a saved search?', 'How many can one person keep?'], has_ui: true },
    },
  }))
  await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), async (route) => {
    const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
    const method = route.request().method()
    const json = (body: unknown) => route.fulfill({ json: body })
    if (p === '/brief' && method === 'PUT') { brief = { ...brief, ...(route.request().postDataJSON() as object) }; return json(brief) }
    if (p === '/brief/approve' && method === 'POST') { brief = { ...brief, ...(route.request().postDataJSON() as object), approved: true }; return json(brief) }
    if (p === '/answers' && method === 'PUT') {
      const { answers } = route.request().postDataJSON() as { answers: { question: string; answer: string; coder_decides: boolean; designer_decides?: boolean; constraint: string }[] }
      let md = brief.markdown.replace(/\n*$/, '\n')
      if (!md.includes('## Answers')) md += '\n## Answers\n'
      for (const a of answers) md += `- ${a.question} → ${a.coder_decides ? 'Coder decides' : a.designer_decides ? 'Designer decides' : a.answer}\n`
      brief = { ...brief, markdown: md }
      return json(brief)
    }
    if (method !== 'GET') return route.fulfill({ status: 405, json: { detail: 'stubbed' } })
    if (p === '') return json(studio({ body: s.body ?? '', options: s.built ? [{ id: 'a', versions: ['v1'] }] : [] }))
    if (p === '/brief') return json(brief)
    if (p === '/options') return json(s.built ? { ...plan, rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Chips', direction: 'Chips above the board', round: 1 }] }], current: 1, picked: 'a' } : plan)
    if (p.endsWith('/screens')) return json({ screens: s.built ? [{ screen: 'Board', status: 'not reviewed', reason: '', version: 'v1', open_items: 0, states: [shot('Default', 'board.png')] }] : [], version: 'v1' })
    if (p.endsWith('/finish-gate')) return json({ can_finish: false, review_version: 'v1', blockers: [], carried: 0, missing_shots: [], open_questions: 0, unapproved: [] })
    if (p.endsWith('/pins')) return json([])
    if (/\/options\/a$/.test(p)) return json({ id: 'a', versions: [version], building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0 })
    if (p.endsWith('/chat')) return json({ messages: [], paused: false })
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
/** On a phone the Start brief button must sit above the fixed bottom tab bar, not behind it. */
async function expectAboveTabBar(page: Page) {
  const vp = page.viewportSize()!
  if (vp.width >= 768) return
  await expect(page.getByTestId('start-go')).toBeInViewport()
  const go = await page.getByTestId('start-go').boundingBox()
  expect(go, 'start-go is laid out').not.toBeNull()
  expect(go!.y + go!.height, 'start-go clear of the tab bar').toBeLessThanOrEqual(vp.height - 56)
}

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

const BRIEF_URL = `/design/${ISSUE}?step=brief`
const answer = (n: number, text: string) => `- ${n === 0 ? 'Who may edit a saved search?' : 'How many can one person keep?'} → ${text}\n`
const withAnswers = (...lines: string[]) => `${BRIEF}\n## Answers\n${lines.join('')}`

test.describe('start and brief', () => {
  test.describe.configure({ mode: 'serial', timeout: 180_000 }) // the tests merge into one shots index.json; each takes four pictures per state
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R7 start: empty', async ({ page }) => {
    await stub(page)
    await page.goto(rp(BRIEF_URL))
    await expect(page.getByTestId('start-hint')).toHaveText('Describe the idea to start.')
    await expect(page.getByTestId('start-go')).toBeDisabled()
    await shoot(page, 'R7', 'start', 'empty', async () => { await expect(page.getByTestId('brief-start')).toBeVisible(); await expectAboveTabBar(page) })
  })

  test('R8 start: filled', async ({ page }) => {
    await stub(page, { body: IDEA })
    await page.goto(rp(BRIEF_URL))
    await expect(page.getByTestId('brief-description')).toHaveValue(IDEA)
    await expect(page.getByTestId('start-go')).toBeEnabled()
    await expect(page.getByTestId('grill-full')).toHaveAttribute('aria-pressed', 'true')
    await page.getByTestId('count-3').click()
    await shoot(page, 'R8', 'start', 'filled', async () => { await expect(page.getByTestId('start-go')).toBeVisible(); await expectAboveTabBar(page) })
  })

  test('skip questions: every open question becomes Designer decides', async ({ page }) => {
    await stub(page, { body: IDEA })
    await page.goto(rp(BRIEF_URL))
    await page.getByTestId('grill-skip').click()
    await page.getByTestId('start-go').click()
    await expect(page.getByTestId('brief-draft')).toBeVisible()
    await expect(page.getByTestId('question-badge-0')).toHaveText('Waiting for the designer')
    await expect(page.getByTestId('question-badge-1')).toHaveText('Waiting for the designer')
    await expect(page.getByTestId('open-questions-left')).toContainText('Nothing needs your answer')
  })

  test('R9 brief: draft', async ({ page }) => {
    await stub(page, { markdown: BRIEF })
    await page.goto(rp(BRIEF_URL))
    await expect(page.getByTestId('brief-draft')).toBeVisible()
    await expect(page.getByTestId('brief-approve')).toHaveText(/Approve brief/)
    await expect(page.getByTestId('question-badge-0')).toHaveText('Open')
    await shoot(page, 'R9', 'brief', 'draft', async () => { await expect(page.getByTestId('open-questions')).toBeVisible() })
  })

  test('R10 brief: approved', async ({ page }) => {
    await stub(page, { markdown: withAnswers(answer(0, 'Coder decides'), answer(1, 'Coder decides')), approved: true })
    await page.goto(rp(BRIEF_URL))
    await expect(page.getByTestId('brief-approved')).toBeVisible()
    await shoot(page, 'R10', 'brief', 'approved', async () => { await expect(page.getByTestId('brief-next')).toContainText('Brief approved') })
  })

  test('R11 brief: edited after approval', async ({ page }) => {
    await stub(page, { markdown: BRIEF, approved: true })
    await page.goto(rp(BRIEF_URL))
    await page.getByTestId('brief-text').fill(`${BRIEF}\n- Share a search with a link\n`)
    await expect(page.getByTestId('brief-changed')).toHaveText(/Edited after approval/)
    await expect(page.getByTestId('brief-approve')).toHaveText(/Approve again/)
    await shoot(page, 'R11', 'brief', 'edited-after-approval', async () => { await expect(page.getByTestId('brief-undo')).toBeVisible() })
  })

  test('R12 brief: question answered', async ({ page }) => {
    await stub(page, { markdown: BRIEF })
    await page.goto(rp(BRIEF_URL))
    await page.getByTestId('question-answer-0').fill('Only the owner')
    await page.getByTestId('question-save-0').click()
    await expect(page.getByTestId('question-badge-0')).toHaveText('Answered')
    await shoot(page, 'R12', 'brief', 'question-answered', async () => { await expect(page.getByTestId('question-0')).toHaveAttribute('data-mode', 'answered') })
  })

  test('R13 brief: question designer decides', async ({ page }) => {
    await stub(page, { markdown: BRIEF })
    await page.goto(rp(BRIEF_URL))
    await page.getByTestId('question-designer-0').click()
    await expect(page.getByTestId('question-badge-0')).toHaveText('Waiting for the designer')
    await shoot(page, 'R13', 'brief', 'question-designer-decides', async () => { await expect(page.getByTestId('question-0')).toHaveAttribute('data-mode', 'pending') })
  })

  test('R14 brief: question skipped', async ({ page }) => {
    await stub(page, { markdown: BRIEF })
    await page.goto(rp(BRIEF_URL))
    await page.getByTestId('question-skip-0').click()
    await expect(page.getByTestId('question-badge-0')).toHaveText('Skipped for now')
    await shoot(page, 'R14', 'brief', 'question-skipped', async () => { await expect(page.getByTestId('question-0')).toHaveAttribute('data-mode', 'skipped') })
  })

  test('R78 brief · cl-item → Approve screens', async ({ page }) => {
    await stub(page, { markdown: BRIEF, approved: true, built: true })
    await page.goto(rp(BRIEF_URL))
    const item = page.locator('a[data-action="nav"][data-testid="cl-screens"]')
    await expect(item).toBeVisible()
    await item.click()
    await expect(page).toHaveURL(/step=approve/)
    await expect(page.getByTestId('approve-grid')).toBeVisible()
  })
})
