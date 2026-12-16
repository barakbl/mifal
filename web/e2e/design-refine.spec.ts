// The Refine step and the automatic review (#948). The studio API is stubbed per state, so every state is exact. Screenshots (360 and
// desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png and are listed in its index.json; a test
// per requirement. Nothing here waits on a timer: every step awaits what it shows.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const ISSUE = 948

const BRIEF = '# Saved searches\n<!-- has-ui: true -->\n\n## Goals\n- Find a ticket fast\n\n## Screens\n- **Board with saved searches**: the list\n  - Default\n  - Long name\n- **Save search dialog**: the dialog\n  - Default\n- **Manage saved searches**: the list\n- **Share link**: the link\n'
const plan = {
  rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Side panel', direction: 'Saved searches in a panel beside the board', round: 1 }] }],
  current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5,
}
const T0 = '2026-12-01T10:00:00Z'
const version = (id: string, over: Record<string, unknown> = {}) => ({
  id, kind: 'build', from_version: null, job: 'j1', cost_usd: 1.2, summary: '', unreached: [], shots_checked: true, created_at: T0, ...over,
})
const V4 = version('v4', { kind: 'apply', from_version: 'v3', summary: '4 changes applied', cost_usd: 0.38 })
const VERSIONS = [
  version('v1', { summary: 'Built from the brief' }),
  version('v2', { kind: 'apply', from_version: 'v1', summary: 'Chips wrap on a phone; the dialog got a name field', cost_usd: 0.31 }),
  version('v3', { kind: 'apply', from_version: 'v2', summary: 'Manage list and share link', cost_usd: 0.27 }),
]
const pin = (id: string, text: string, over: Record<string, unknown> = {}) => ({
  id, selector: '#saved-chips', rx: 0.5, ry: 0.5, text, status: 'approved', reason: '', created_at: T0, source: 'you',
  screen: 'Board with saved searches', state: 'Default', viewport: 'desktop', version: 'v3', ...over,
})
const OPEN = [
  pin('c-118', 'Let the saved search chips wrap instead of scrolling sideways.'),
  pin('c-119', 'Move Save into the dialog footer so it is always visible.', { source: 'chat', screen: 'Save search dialog' }),
  pin('c-120', 'Show the number of saved searches next to the Manage link.', { source: 'brief', screen: 'Manage saved searches' }),
  pin('c-121', 'The name field needs a visible label.', { source: 'ui', screen: 'Save search dialog', severity: 'should_fix', status: 'proposed', review: 'r1' }),
]
const APPLIED = OPEN.map((p) => ({ ...p, status: 'applied', applied_in: 'v4', unverified: false, reason: 'applied in v4' }))
const UNVERIFIED = APPLIED.map((p, i) => (i === 2 ? { ...p, unverified: true, reason: 'its state did not open: the Manage list was not reached' } : p))
const FINDINGS = [
  pin('c-119', 'Move Save into the dialog footer so it is always visible.', { source: 'ui', severity: 'should_fix', status: 'proposed', review: 'r1', screen: 'Save search dialog' }),
  pin('c-123', 'The ellipsis hides the last chip on a 360 px phone; it should scroll.', { source: 'ux', severity: 'should_fix', status: 'proposed', review: 'r1' }),
  pin('c-124', 'The Save button gives no feedback while saving; add a spinner and keep the width.', { source: 'ui', severity: 'should_fix', status: 'proposed', review: 'r1', screen: 'Save search dialog', state: 'Saving' }),
]
const job = (over: Record<string, unknown> = {}) => ({
  id: 'j9', kind: 'apply', status: 'running', model: null, started_at: new Date(Date.now() - 45_000).toISOString(), ended_at: null, duration_ms: null, cost_usd: 0.12, cap_usd: 2,
  num_turns: null, prompt_file: null, output_file: null, error: null, option: 'a', version: 'v4', phase: 'working', applying: 4, last_activity_at: new Date().toISOString(), ...over,
})
const reviewInfo = (over: Record<string, unknown> = {}) => ({
  id: 'r1', version: 'v3', status: 'done', reviewers: [], started_at: T0, error: '', summaries: {}, findings: 0, repeats: 0, bumped: 0, dropped: 0, reopened: 0, previous: null,
  merge: 'ai', warnings: [], scope: [], nothing_changed: false, skipped_nice: 0, no_shot: 0, ...over,
})
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const screenOf = (screen: string, over: Record<string, unknown> = {}) => ({
  screen, status: 'not reviewed', reason: '', version: 'v3', open_items: 0, states: [{ state: 'Default', file: `${screen}.png`, reached: true, override: '' }], ...over,
})
const BADGED = [
  screenOf('Board with saved searches', { review: 'changed', reviewed_in: 'v3', open_items: 1 }),
  screenOf('Save search dialog', { review: 'reviewed', reviewed_in: 'v4' }),
  screenOf('Manage saved searches', { review: 'clean', reviewed_in: 'v4' }),
  screenOf('Share link', { review: 'reviewed', reviewed_in: 'v3' }),
]
const PLAIN = BADGED.map((s) => ({ ...s, review: null, reviewed_in: '' }))
/** The demo: a click on its header reports the element, as the pin script of a real demo does (the frame is sandboxed, so this runs there). */
const demoHtml = (ok: boolean) => (ok
  ? `<!doctype html><title>Demo</title><body style="margin:0;font:15px sans-serif;background:#f8f8f8"><header id="saved-chips" style="padding:14px;display:flex;gap:8px;flex-wrap:wrap;background:#fff;border-bottom:1px solid #ddd"><b>Board</b><span style="padding:2px 10px;border-radius:99px;background:#dbeafe">Bugs · assigned to me</span><span style="padding:2px 10px;border-radius:99px;background:#eee">Release 4.2</span><span style="padding:2px 10px;border-radius:99px;background:#eee">+ Save search</span></header><main style="display:grid;grid-template-columns:repeat(3,1fr);gap:12px;padding:14px"><section><b>To do · 4</b><p style="background:#fff;padding:8px;border-radius:8px">Export fails on Safari</p></section><section><b>Doing · 2</b><p style="background:#fff;padding:8px;border-radius:8px">Drag cards between lanes</p></section><section><b>Done · 9</b><p style="background:#fff;padding:8px;border-radius:8px">Dark mode toggle</p></section></main><script>document.getElementById('saved-chips').addEventListener('click',function(){parent.postMessage({source:'mifal-pin',type:'pin',selector:'header#saved-chips',rx:.5,ry:.5,label:'saved chips',text:'Bugs',box:{x:0,y:0,w:300,h:50,vw:600,vh:400}},'*')})</script>`
  : '<!doctype html><title>Error</title>')

interface Scenario {
  studio?: Record<string, unknown>; versions?: unknown[]; pins?: unknown[]; building?: unknown; failed?: unknown
  review?: Record<string, unknown> | null; findings?: unknown[]; auto?: boolean; screens?: unknown[]; demoOk?: boolean; gate?: Record<string, unknown>
}

/** Answers every studio request of the issue from `s`. The review switch (PUT settings) changes what the review answers, like the server. */
async function stub(page: Page, s: Scenario = {}) {
  const versions = s.versions ?? VERSIONS
  const calls = { put: [] as unknown[], post: [] as string[] }
  let auto = s.auto ?? true
  await page.route(/\/screenshots\//, (route) => route.fulfill({ contentType: 'image/png', body: PNG }))
  await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), async (route) => {
    const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
    const json = (body: unknown, status = 200) => route.fulfill({ status, json: body })
    const method = route.request().method()
    if (method === 'PUT' && p === '/settings') {
      const body = route.request().postDataJSON() as { auto_review: boolean }
      calls.put.push(body)
      auto = body.auto_review
      return json({ auto_review: auto })
    }
    if (method === 'POST') { calls.post.push(p); return json({}, 202) }
    if (p === '') {
      return json({
        ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Saved searches on the board', body: '', budget_usd: 5, spent_usd: 1.2, remaining_usd: 3.8,
        paused: false, jobs: [], options: [{ id: 'a', versions: (versions as { id: string }[]).map((v) => v.id) }], ...s.studio,
      })
    }
    if (p === '/brief') return json({ markdown: BRIEF, has_ui: true, approved: true, comment_url: null, demos_exist: true })
    if (p === '/options') return json(plan)
    if (p.endsWith('/screens')) return json({ screens: s.screens ?? PLAIN, version: 'v3' })
    if (p.endsWith('/finish-gate')) return json({ can_finish: false, review_version: 'v3', blockers: [], carried: 0, missing_shots: [], open_questions: 0, unapproved: [], ...s.gate })
    if (p.endsWith('/pins')) return json(s.pins ?? [])
    if (p.endsWith('/review')) {
      const shots = s.review?.status === 'running' ? Array.from({ length: 16 }, (_, i) => ({ screen: 'S', state: `s${i}`, viewport: '360', theme: 'light', file: 'x.png', reached: true })) : []
      return json({
        review: s.review === undefined ? null : s.review, findings: s.findings ?? [], gate: { can_finish: false, review_version: null, blockers: [] },
        shots: { status: 'ok', error: '', shots, made_at: T0 }, auto,
      })
    }
    if (p.endsWith('/screenshots')) return json({ status: 'ok', error: '', shots: [], made_at: T0 })
    if (/\/options\/a$/.test(p)) return json({ id: 'a', versions, building: s.building ?? null, failed: s.failed ?? null, brief_changed: false, pending_messages: 0, approved: 0 })
    if (p.includes('/jobs/')) return json({ steps: [], latest: null, counts: { edits: 0, reads: 0, commands: 0, other: 0 } })
    if (p.endsWith('/chat')) return json({ messages: [], paused: false })
    if (p.includes('/demo/')) return route.fulfill({ status: s.demoOk === false ? 500 : 200, contentType: 'text/html', body: demoHtml(s.demoOk !== false) })
    return route.fulfill({ status: 404, json: { detail: 'not stubbed' } })
  })
  return calls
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

const REFINE = `/design/${ISSUE}?step=refine`
const ready = (page: Page, id: string) => async () => { await expect(page.getByTestId(id)).toBeVisible() }
const WITH_V4 = { versions: [...VERSIONS, V4] }

test.describe('refine and the automatic review', () => {
  test.describe.configure({ mode: 'serial', timeout: 180_000 }) // the tests merge into one shots index.json; each takes four pictures per state
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R21 refine: demo with inspector', async ({ page }) => {
    await stub(page, { pins: OPEN })
    await page.goto(rp(REFINE))
    await page.getByTestId('inspect-toggle').click()
    await expect(page.getByTestId('inspect-toggle')).toHaveAttribute('aria-pressed', 'true')
    await page.frameLocator('[data-testid=demo-frame]').locator('#saved-chips').click()
    await expect(page.getByTestId('inspector-box')).toBeVisible()
    await expect(page.getByTestId('inspector-target')).toContainText('saved chips')
    await shoot(page, 'R21', 'refine', 'demo-with-inspector', ready(page, 'inspector-box'))
  })

  test('R22 refine: changes list empty', async ({ page }) => {
    await stub(page)
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('pins-empty')).toContainText('No changes yet')
    await expect(page.getByTestId('apply-changes')).toBeDisabled()
    await shoot(page, 'R22', 'refine', 'changes-list-empty', ready(page, 'pins-empty'))
    await page.getByTestId('next-inspect').click()
    await expect(page.getByTestId('inspect-toggle')).toHaveAttribute('aria-pressed', 'true')
  })

  test('R23 refine: changes list with items, their source and status', async ({ page }) => {
    await stub(page, { pins: OPEN })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('pin-source-c-118')).toContainText('You')
    await expect(page.getByTestId('pin-source-c-119')).toContainText('Chat')
    await expect(page.getByTestId('pin-source-c-120')).toContainText('Brief')
    await expect(page.getByTestId('pin-source-c-121')).toContainText('UI review')
    await expect(page.getByTestId('apply-changes')).toContainText('Apply 3 changes')
    await expect(page.getByTestId('refine-next')).toContainText('Apply 3 changes')
    await shoot(page, 'R23', 'refine', 'changes-list-with-items', ready(page, 'apply-changes'))
  })

  test('R24 refine: applying', async ({ page }) => {
    await stub(page, { pins: OPEN, building: job(), studio: { jobs: [job()] } })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('design-working')).toBeVisible()
    await expect(page.getByTestId('pin-status-c-118')).toContainText('Applying')
    await expect(page.getByTestId('apply-changes')).toBeDisabled()
    await shoot(page, 'R24', 'refine', 'applying', ready(page, 'design-working'))
  })

  test('R25 refine: applied, with every self-check passed', async ({ page }) => {
    await stub(page, { pins: APPLIED, ...WITH_V4, review: reviewInfo({ version: 'v4' }) })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('pin-status-c-118')).toContainText('Applied · checked')
    await expect(page.getByTestId('refine-next')).toContainText('Approve the screens of v4')
    await shoot(page, 'R25', 'refine', 'applied', ready(page, 'refine-next'))
  })

  test('R26 refine: applied but unverified', async ({ page }) => {
    await stub(page, { pins: UNVERIFIED, ...WITH_V4 })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('pin-unverified-c-120')).toContainText('Applied, unverified')
    await expect(page.getByTestId('refine-next')).toContainText('Look at 1 change that was not verified')
    await shoot(page, 'R26', 'refine', 'applied-but-unverified', ready(page, 'pin-unverified-c-120'))
  })

  test('R27 refine: job running while you keep working', async ({ page }) => {
    const queued = pin('c-122', 'Say which search already uses the name, with a link to it.', { created_at: new Date(Date.now() + 3_600_000).toISOString(), screen: 'Save search dialog' })
    await stub(page, { pins: [...OPEN.slice(0, 3), queued], building: job(), studio: { jobs: [job()] } })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('pin-status-c-122')).toContainText('Next round')
    await expect(page.getByTestId('keep-working')).toContainText('keep pinning and chatting')
    await shoot(page, 'R27', 'refine', 'job-running-while-you-keep-working', ready(page, 'keep-working'))
  })

  test('R28 R55 refine and errors: the demo did not load', async ({ page }) => {
    await stub(page, { pins: OPEN, demoOk: false })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('demo-error')).toContainText('The demo did not load')
    await expect(page.getByTestId('demo-restore')).toContainText('Restore v2')
    await shoot(page, 'R28', 'refine', 'demo-did-not-load', ready(page, 'demo-error'))
    await shoot(page, 'R55', 'errors', 'demo-did-not-load', ready(page, 'demo-error'))
  })

  test('R34 review: auto review running', async ({ page }) => {
    await stub(page, { pins: APPLIED, ...WITH_V4, review: reviewInfo({ version: 'v4', status: 'running' }) })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('review-running')).toContainText('Reviewing v4')
    await expect(page.getByTestId('review-toggle')).toBeChecked()
    await shoot(page, 'R34', 'review', 'auto-review-running', ready(page, 'review-running'))
  })

  test('R35 review: findings in the changes list', async ({ page }) => {
    await stub(page, { pins: FINDINGS, findings: FINDINGS, review: reviewInfo({ findings: 3 }) })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('review-findings')).toContainText('3 things worth changing')
    await expect(page.getByTestId('review-findings')).toContainText('Another round is worth it')
    await expect(page.getByTestId('pin-source-c-123')).toContainText('UX review')
    await shoot(page, 'R35', 'review', 'findings-in-the-changes-list', ready(page, 'review-findings'))
  })

  test('R36 R58 review: a badge per screen (reviewed, changed since the last review, clean)', async ({ page }) => {
    await stub(page, { pins: APPLIED, ...WITH_V4, screens: BADGED, review: reviewInfo({ version: 'v4' }) })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('review-screen-row')).toHaveCount(4)
    await expect(page.getByTestId('review-badge')).toHaveText(['Changed since review', 'Reviewed', 'Clean', 'Reviewed'])
    await expect(page.getByTestId('review-changed-note')).toContainText('1 screen changed since the review')
    await shoot(page, 'R36', 'review', 'per-screen-badge-reviewed-changed-since-', ready(page, 'review-screens'))
    await shoot(page, 'R58', 'review', 'per-screen-status-and-review-badge', ready(page, 'review-screens'))
  })

  test('R37 review: another round is not needed', async ({ page }) => {
    await stub(page, { pins: APPLIED, ...WITH_V4, review: reviewInfo({ version: 'v4' }) })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('review-not-needed')).toContainText('Another round is not needed.')
    await shoot(page, 'R37', 'review', 'another-round-not-needed', ready(page, 'review-not-needed'))
  })

  test('R38 review: review turned off', async ({ page }) => {
    await stub(page, { pins: OPEN, auto: false, review: reviewInfo() })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('review-off')).toContainText('Review is off. Applies are not reviewed; Finish never needs a review.')
    await expect(page.getByTestId('review-toggle')).not.toBeChecked()
    await expect(page.getByTestId('start-review')).toContainText('Review v3 once')
    await shoot(page, 'R38', 'review', 'review-turned-off', ready(page, 'review-off'))
  })

  test('R53 errors: job failed', async ({ page }) => {
    const failed = job({ status: 'failed', phase: 'failed', error: 'Rebuild the demo exited with code 1', cost_usd: 0.18, ended_at: T0 })
    await stub(page, { pins: OPEN, failed })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('design-job-failed')).toContainText('Rebuild the demo exited with code 1')
    await expect(page.getByTestId('design-job-retry')).toContainText('Retry')
    await shoot(page, 'R53', 'errors', 'job-failed', ready(page, 'design-job-failed'))
  })

  test('R54 errors: budget ran out', async ({ page }) => {
    await stub(page, { pins: OPEN, studio: { paused: true, spent_usd: 5, remaining_usd: 0 } })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('budget-ran-out')).toContainText('The budget ran out')
    await expect(page.getByTestId('apply-changes')).toBeDisabled()
    await shoot(page, 'R54', 'errors', 'budget-ran-out', ready(page, 'budget-ran-out'))
  })

  test('R70 Finish never requires a review; the review runs after each Apply and can be switched off', async ({ page }) => {
    const calls = await stub(page, { pins: [], review: null })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('review-none')).toContainText('Runs after each Apply')
    await expect(page.getByTestId('review-toggle')).toBeChecked()
    await page.getByTestId('review-toggle').click()
    await expect(page.getByTestId('review-off')).toContainText('Review is off. Applies are not reviewed; Finish never needs a review.')
    expect(calls.put).toEqual([{ auto_review: false }])
    // with no review at all, Finish still opens and asks for no review
    await page.getByTestId('finish-design').click()
    await expect(page.getByTestId('finish-popup')).toBeVisible()
    await expect(page.getByTestId('finish-popup')).not.toContainText(/review (is|was) (needed|required)|no review yet/i)
  })

  test('Refine · a done cl-item is not a link; the open changes item goes to the changes list', async ({ page }) => {
    await stub(page, { pins: OPEN })
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('design-canvas')).toBeVisible()
    const item = page.locator('a[data-action="nav"][data-testid="cl-changes"]')
    if (!(await item.isVisible())) await page.getByRole('button', { name: /Before Finish/ }).click() // collapsed on a phone only
    await expect(page.locator('a[data-testid="cl-brief"]')).toHaveCount(0) // the brief is approved: nothing to fix
    await item.click()
    await expect(page).toHaveURL(/step=refine/)
    await expect(page.locator('#changes-panel')).toBeInViewport()
    await page.getByTestId('step-brief').click()
    await expect(page).toHaveURL(/step=brief/)
    await expect(page.getByTestId('brief-approved').or(page.getByTestId('brief-draft'))).toBeVisible()
  })
})
