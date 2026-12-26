// Approve screens, the Finish popup and the first-run tour (#950). The studio API is stubbed per state, so every state is exact.
// Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png and are
// listed in its index.json; a test per requirement. Nothing here waits on a timer: every step awaits what it shows.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const ISSUE = 950

const studio = (over: Record<string, unknown> = {}) => ({
  ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Saved searches on the board', body: '',
  budget_usd: 5, spent_usd: 1.2, remaining_usd: 3.8, paused: false, jobs: [], options: [{ id: 'a', versions: ['v2'] }], ...over,
})
const OPEN_Q = '# Saved searches\n<!-- has-ui: true -->\n\n## Goals\n- Find a ticket fast\n\n## Screens\n- **Board**: the list\n  - Empty\n\n## Open questions\n- Who may edit a saved search?\n'
const CLEAR = '# Saved searches\n<!-- has-ui: true -->\n\n## Goals\n- Find a ticket fast\n\n## Screens\n- **Board**: the list\n  - Empty\n'
const plan = {
  rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Chips above the board', direction: 'Saved searches as chips, one tap to apply', round: 1 }] }],
  current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5,
}
const version = (id: string) => ({ id, kind: 'build', from_version: null, job: 'j1', cost_usd: 1.2, summary: '', unreached: [], shots_checked: true, created_at: '2026-12-01T10:00:00Z' })
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const shot = (state: string, file: string, reached = true) => ({ state, file, reached, override: '' })
const screenOf = (screen: string, status: string, p: Record<string, unknown> = {}) => ({
  screen, status, reason: '', version: 'v2', open_items: 0, states: [shot('Default', `${screen}.png`)], ...p,
})
const gateOf = (over: Record<string, unknown> = {}) => ({ can_finish: false, review_version: 'v2', blockers: [], carried: 0, missing_shots: [], open_questions: 0, unapproved: [], ...over })

const SCREENS = [
  screenOf('Board', 'not reviewed'),
  screenOf('Save dialog', 'has open items', { reason: 'changed by v2: the Save button moved into the footer', open_items: 1 }),
  screenOf('Manage saved searches', 'not reviewed', { states: [shot('Default', 'manage.png'), shot('Error', '', false)] }),
  screenOf('Board with saved searches', 'not reviewed', { states: [shot('Long name', 'long.png')] }),
  screenOf('Print view', 'not needed', { reason: 'Covered by Board: the print view is the same list without the chips' }),
]
const MISSING = [{ screen: 'Manage saved searches', state: 'Error', why: 'The error needs the server to refuse a save; the demo cannot do that' }]

const PROPOSAL = {
  tickets: [
    { key: 't1', title: 'Saved searches: list and apply', body: 'The chips above the board.', blocked_by: [], screens: [], workflow: null, start: true, flows: [], requirements: ['R1', 'R2'] },
    { key: 't2', title: 'Saved searches: save and manage', body: 'The Save dialog and the manage list.', blocked_by: ['t1'], screens: [], workflow: null, start: false, flows: [], requirements: ['R3'] },
  ],
  umbrella_title: 'Saved searches on the board', design_path: 'docs/design/950-saved-searches/', has_ui: true,
  files: ['brief.md', 'screenshots/board--default/360-light.png'], fallback: false, paused: false, workflows: ['dev'], default_workflow: 'dev', flows: [], flows_note: '',
  requirements: [
    { id: 'R1', text: 'The board shows saved searches as chips', kind: 'screen', screen: 'Board', state: null, source: 'brief', ticket: 't1', verify: 'screenshot' },
    { id: 'R2', text: 'One tap on a chip applies the search', kind: 'flow', screen: 'Board', state: null, source: 'brief', ticket: 't1', verify: 'e2e' },
    { id: 'R3', text: 'A long name is cut with an ellipsis', kind: 'state', screen: 'Manage saved searches', state: 'Long name', source: 'brief', ticket: 't2', verify: 'screenshot' },
  ],
}
const RESULT = {
  pr: { number: 961, url: 'https://github.com/acme/board/pull/961' },
  items: [
    { key: 't1', number: 962, url: 'https://github.com/acme/board/issues/962', started: true, error: null, warning: null },
    { key: 't2', number: 963, url: 'https://github.com/acme/board/issues/963', started: false, error: null, warning: null },
  ],
  umbrella: { number: 964, url: 'https://github.com/acme/board/issues/964' }, umbrella_error: null, notes_written: 2, closed: true, errors: [],
}

interface Scenario {
  brief?: string; surface?: string[]; designerAnswers?: Record<string, string>; screens?: unknown[]; gate?: Record<string, unknown>; jobs?: unknown[]; approvals?: string[]; finishBodies?: Record<string, unknown>[]
  /** the screenshot and review fields of the screens list (#1410), as the server sends them */
  fields?: Record<string, unknown>
  /** every approval is refused with this message (422), like the server does */
  refuse?: string
  /** the requests that started a review or took the screenshots */
  started?: string[]
  /** what `POST /split/check` answers (#1416): the default is a list with nothing to fix */
  check?: Record<string, unknown>
  /** what `POST /split/propose` answers: the default is the two-ticket list */
  proposal?: Record<string, unknown>
}

/** What the server says about the newest version: reviewed, screenshots there. */
const REVIEWED = { shots_status: 'ok', shots_error: '', reviewed: true, review_running: false, review_error: '' }
const NEVER = { ...REVIEWED, reviewed: false }
/** A version with no screenshots: no state reached. */
const unshot = (screens: unknown[]) => screens.map((x) => ({ ...(x as Record<string, unknown>), states: [shot('Default', '', false)] }))

/** Answers every studio request of the issue from `s`. Approving a screen changes it, like the server. */
async function stub(page: Page, s: Scenario = {}) {
  const live = { fields: s.fields ?? {} as Record<string, unknown>, screens: undefined as unknown[] | undefined }
  const screens = (s.screens ?? SCREENS).map((x) => ({ ...(x as Record<string, unknown>) })) as Record<string, unknown>[]
  let approved = false
  const gate = () => gateOf({
    ...s.gate,
    ...(approved ? { can_finish: true, unapproved: [], missing_shots: [] } : {}),
  })
  await page.route(/\/screenshots\//, (route) => route.fulfill({ contentType: 'image/png', body: PNG }))
  await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), async (route) => {
    const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
    const json = (body: unknown) => route.fulfill({ json: body })
    if (route.request().method() === 'POST') {
      if (p.endsWith('/screens/approve')) {
        const { screen } = route.request().postDataJSON() as { screen: string }
        if (s.refuse) return route.fulfill({ status: 422, json: { detail: s.refuse, reason: 'bad_pin' } })
        s.approvals?.push(screen)
        for (const x of screens) if (x.screen === screen) x.status = 'approved'
        approved = screens.every((x) => x.status === 'approved' || x.status === 'not needed')
        return json({ screens, version: 'v2', ...live.fields })
      }
      if (/\/versions\/v2\/screenshots$/.test(p)) {
        s.started?.push('screenshots')
        return route.fulfill({ status: 202, json: { status: 'running', error: '', shots: [], made_at: '', unreached: [] } })
      }
      if (/\/versions\/v2\/review$/.test(p)) {
        s.started?.push('review')
        return route.fulfill({ status: 202, json: { id: 'r1', version: 'v2', status: 'running', reviewers: [], started_at: '', error: '', summaries: {} } })
      }
      if (p === '/split/propose') return json(s.proposal ?? PROPOSAL)
      if (p === '/split/check') return json(s.check ?? { stale: false, blockers: [], restated: [] })
      if (p === '/finish') {
        s.finishBodies?.push(route.request().postDataJSON() as Record<string, unknown>)
        return json(RESULT)
      }
      return route.fulfill({ status: 405, json: { detail: 'stubbed' } })
    }
    if (p === '') return json(studio({ jobs: s.jobs ?? [] }))
    if (p === '/brief') return json({ markdown: s.brief ?? CLEAR, has_ui: true, approved: true, comment_url: null, demos_exist: true, surface_questions: s.surface ?? [], designer_answers: s.designerAnswers ?? {} })
    if (p === '/options') return json(plan)
    if (p.endsWith('/screens')) return json({ screens: live.screens ?? screens, version: 'v2', ...live.fields })
    if (p.endsWith('/finish-gate')) return json(gate())
    if (p.endsWith('/pins')) return json([])
    if (/\/options\/a$/.test(p)) return json({ id: 'a', versions: [version('v1'), version('v2')], building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0 })
    if (p.endsWith('/chat')) return json({ messages: [], paused: false })
    if (p.includes('/demo/')) return route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>Demo</title><main style="font:16px sans-serif;padding:24px"><h1>Saved searches</h1></main>' })
    return route.fulfill({ status: 404, json: { detail: 'not stubbed' } })
  })
  return live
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

const APPROVE = `/design/${ISSUE}?step=approve`
const grid = (page: Page) => expect(page.getByTestId('approve-grid')).toBeVisible()

test.describe('approve, finish and tour', () => {
  test.describe.configure({ mode: 'serial', timeout: 180_000 }) // the tests merge into one shots index.json; each takes four pictures per state
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R39 approve screens: the grid with Approve all', async ({ page }) => {
    await stub(page, { gate: { missing_shots: MISSING, unapproved: SCREENS.slice(0, 4).map((x) => x.screen) } })
    await page.goto(rp(APPROVE))
    await grid(page)
    await expect(page.getByTestId('approve-card')).toHaveCount(5)
    // the screen with an open change starts unticked: approving it would leave the change out
    await expect(page.getByTestId('approve-all')).toContainText('Approve all (2 ticked)')
    await shoot(page, 'R39', 'approve-screens', 'grid-with-approve-all', async () => { await expect(page.getByTestId('approve-all')).toBeVisible() })
    await page.getByTestId('approve-all').click()
    await expect(page.getByTestId('approve-count')).toContainText('3 of 5')
  })

  test('R40 approve screens: a screen reopened by a later version', async ({ page }) => {
    await stub(page)
    await page.goto(rp(APPROVE))
    await page.getByTestId('filter-reopened').click()
    await expect(page.getByTestId('badge-reopened')).toHaveText(/Reopened by v2/)
    await expect(page.getByTestId('card-banner')).toContainText('Save button moved')
    await shoot(page, 'R40', 'approve-screens', 'screen-reopened-by-a-later-version', async () => { await expect(page.getByTestId('card-banner')).toBeVisible() })
  })

  test('R41 approve screens: a state not reached', async ({ page }) => {
    await stub(page, { gate: { missing_shots: MISSING } })
    await page.goto(rp(APPROVE))
    await page.getByTestId('filter-no-shot').click()
    await expect(page.getByTestId('card-missing')).toContainText('Error')
    await expect(page.getByTestId('card-override')).toBeDisabled() // a reason is needed
    await page.getByTestId('card-override-reason').fill('Only a server refusal shows it')
    await expect(page.getByTestId('card-override')).toBeEnabled()
    await shoot(page, 'R41', 'approve-screens', 'state-not-reached', async () => { await expect(page.getByTestId('card-missing')).toBeVisible() })
  })

  test('R42 approve screens: not needed', async ({ page }) => {
    await stub(page)
    await page.goto(rp(APPROVE))
    await page.getByTestId('filter-not-needed').click()
    await expect(page.getByTestId('card-reason')).toContainText('Covered by Board')
    await shoot(page, 'R42', 'approve-screens', 'not-needed', async () => { await expect(page.getByTestId('card-reason')).toBeVisible() })
  })

  test('R45 R67 finish popup: missing items with inline fixes, Finish never greyed', async ({ page }) => {
    await stub(page, { brief: OPEN_Q, gate: { missing_shots: MISSING, open_questions: 1 } })
    await page.goto(rp(APPROVE))
    await expect(page.getByTestId('finish-design')).toBeEnabled()
    await page.getByTestId('finish-design').click()
    await expect(page.getByTestId('fix-screens')).toBeVisible()
    await expect(page.getByTestId('fix-shots')).toBeVisible()
    await expect(page.getByTestId('fix-questions')).toBeVisible()
    // R67: a fix is made in place, with no navigation
    const url = page.url()
    await expect(page.getByTestId('fix-shot-override')).toBeDisabled()
    await page.getByTestId('fix-shot-reason').fill('Only a server refusal shows it')
    await expect(page.getByTestId('fix-shot-override')).toBeEnabled()
    expect(page.url()).toBe(url)
    await shoot(page, 'R45', 'finish-popup', 'missing-items-with-inline-fixes', async () => { await expect(page.getByTestId('finish-popup')).toBeVisible() }, false)
  })

  test('#1501 finish popup: an old Coder decides on a dialog question shows its field, at 360 and on a computer, light and dark', async ({ page }) => {
    const q = 'Delete: undo or a confirm dialog, and for which kinds of item?'
    const md = `# Saved searches\n<!-- has-ui: true -->\n\n## Screens\n- **Board**: the list\n  - Empty\n\n## Open questions\n- ${q}\n\n## Answers\n- ${q} → Coder decides\n`
    await stub(page, {
      brief: md, surface: [q], designerAnswers: { [q]: 'Undo for a card, a dialog for a whole list.' },
      gate: { open_questions: 0, can_finish: false, blockers: ['The surface is a design decision.'], items: [{ kind: 'surface', message: 'The surface is a design decision.' }] },
    })
    await page.goto(rp(APPROVE))
    await page.getByTestId('finish-design').click()
    await expect(page.getByTestId('fix-questions')).toBeVisible()
    for (const v of VIEWPORTS) {
      for (const theme of THEMES) {
        await page.setViewportSize({ width: v.width, height: v.height })
        await page.emulateMedia({ colorScheme: theme })
        await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
        await expect(page.getByTestId('question-answer-0')).toHaveValue('Undo for a card, a dialog for a whole list.')
        await expect(page.getByTestId('question-coder-0')).toBeDisabled()
        await expect(page.getByTestId('question-save-0')).toBeVisible()
        expect(await noHorizontalScroll(page), `no sideways scroll at ${v.name} ${theme}`).toBe(true)
      }
    }
  })

  test('R46 R68 finish popup: use the recommended choices', async ({ page }) => {
    const approvals: string[] = []
    await stub(page, { gate: { missing_shots: MISSING }, approvals })
    await page.goto(rp(APPROVE))
    await page.getByTestId('finish-design').click()
    await page.getByTestId('finish-recommended').click()
    await expect(page.getByTestId('recommended-list')).toContainText('Approve 3 screens')
    await shoot(page, 'R46', 'finish-popup', 'use-the-recommended-choices', async () => { await expect(page.getByTestId('recommended-list')).toBeVisible() }, false)
  })

  test('R68 finish popup: the recommended choices approve every open screen, then the split opens', async ({ page }) => {
    const approvals: string[] = []
    await stub(page, { gate: { unapproved: SCREENS.slice(0, 4).map((x) => x.screen) }, approvals })
    await page.goto(rp(APPROVE))
    await page.getByTestId('finish-design').click()
    await page.getByTestId('finish-recommended').click()
    await page.getByTestId('finish-recommended-go').click()
    await expect(page.getByTestId('finish-dialog')).toBeVisible()
    expect([...approvals].sort()).toEqual(['Board', 'Board with saved searches', 'Manage saved searches', 'Save dialog'])
  })

  test('R47 R48 R63 R76 finish popup: splitting into tickets, then done with the links', async ({ page }) => {
    const finishBodies: Record<string, unknown>[] = []
    await stub(page, { finishBodies, screens: SCREENS.map((x) => screenOf(x.screen, x.status === 'not needed' ? 'not needed' : 'approved')), gate: { can_finish: true } })
    await page.goto(rp(`/design/${ISSUE}`))
    await page.getByTestId('finish-design').click()
    const dialog = page.getByTestId('finish-dialog')
    await expect(dialog.getByTestId('finish-create')).toBeVisible()
    await expect(dialog.getByTestId('split-requirements')).toBeVisible()
    await expect(dialog.getByTestId('split-docs-pr')).toBeVisible()
    await shoot(page, 'R47', 'finish-popup', 'splitting-into-tickets', async () => { await expect(dialog.getByTestId('split-requirements')).toBeVisible() }, false)
    // R63: every requirement has an owner (#1503: folded behind a count; opening it shows the list); the umbrella and the docs PR are set here
    await expect(dialog.getByTestId('split-requirements')).toContainText('all have a ticket')
    await dialog.getByTestId('split-requirements').locator('summary').click()
    for (const id of ['R1', 'R2', 'R3']) {
      await expect(dialog.getByTestId(`requirement-${id}`)).toBeVisible()
      await expect(dialog.getByTestId(`requirement-owner-${id}`)).toBeVisible()
    }
    await expect(dialog.getByTestId('finish-needs-you')).toContainText('Nothing needs you')
    await expect(dialog.getByTestId('finish-ready')).toContainText('Ready to create 2 tickets') // #1416: nothing to fix
    await expect(dialog.getByTestId('split-umbrella')).toHaveValue('Saved searches on the board')
    await shoot(page, 'R63', 'finish-popup', 'requirements-with-owners', async () => { await expect(dialog.getByTestId('split-requirements')).toBeVisible() }, false)
    // R76: the second ticket waits for the first (the building order is folded)
    await dialog.getByTestId('split-order').locator('summary').click()
    await expect(dialog.getByTestId('split-order-1')).toBeVisible()
    await expect(dialog.getByTestId('split-order-2')).toContainText('after the ones above')
    await dialog.getByTestId('finish-create').click()
    await expect(dialog.getByTestId('finish-result')).toContainText('The design is finished')
    await expect(dialog.getByTestId('finish-result').getByRole('link', { name: /961/ })).toHaveAttribute('href', RESULT.pr.url)
    expect(finishBodies).toHaveLength(1)
    expect(finishBodies[0].umbrella_title).toBe('Saved searches on the board')
    const tickets = finishBodies[0].tickets as { key: string; blocked_by: string[] }[]
    expect(tickets.find((t) => t.key === 't2')?.blocked_by).toEqual(['t1'])
    await shoot(page, 'R48', 'finish-popup', 'done', async () => { await expect(dialog.getByTestId('finish-result')).toBeVisible() }, false)
  })

  const CHECKS = {
    stale: false,
    blockers: [
      { kind: 'owner', message: 'no ticket owns [R3] Saved searches survive a reload', ticket: '', requirement: 'R3', flow: '', screen: '', criterion: '', suggest: 't2' },
      { kind: 'criteria', message: "error: ticket 't1' criterion 'The board shows [R2]' names [R2], owned by ticket 't2'. next: give [R2] to this ticket too, or drop it from the criterion.", ticket: 't1', requirement: 'R2', flow: '', screen: '', criterion: 'The board shows [R2]', suggest: 't1' },
    ],
    restated: [],
  }

  for (const [name, size] of [['desktop', { width: 1280, height: 900 }], ['phone', { width: 360, height: 780 }]] as const) {
    test(`#1416 finish dialog on ${name}: the groups, a fix in place and an out-of-date list`, async ({ page }) => {
      const check: Record<string, unknown> = { ...CHECKS }
      await stub(page, { screens: SCREENS.map((x) => screenOf(x.screen, x.status === 'not needed' ? 'not needed' : 'approved')), gate: { can_finish: true }, check })
      await page.setViewportSize(size)
      await page.goto(rp(`/design/${ISSUE}`))
      await page.getByTestId('finish-design').click()
      const dialog = page.getByTestId('finish-dialog')
      await expect(dialog.getByTestId('finish-must-fix')).toContainText('2 things need you before Finish')
      await expect(dialog.getByTestId('fix-give-R3')).toBeVisible()
      await expect(dialog.getByTestId('fix-drop-ref-R2')).toBeVisible()
      await expect(dialog.getByTestId('finish-create')).toBeDisabled()
      expect(await noHorizontalScroll(page)).toBe(true)
      if (name === 'phone') for (const id of ['fix-give-R3', 'fix-drop-ref-R2', 'finish-create']) await expect.poll(async () => (await dialog.getByTestId(id).boundingBox())?.height ?? 0, { message: `${id} height` }).toBeGreaterThanOrEqual(43.5)
      await shoot(page, '#1416', 'finish-popup', `must-fix-${name}`, async () => { await expect(dialog.getByTestId('finish-must-fix')).toBeVisible() }, false)
      await page.setViewportSize(size) // `shoot` visited every size
      // the design changed after the list was made: a banner, and Finish says why it is off
      check.blockers = []
      check.stale = true
      await dialog.getByTestId('split-title-t1').fill('Saved searches, again')
      await expect(dialog.getByTestId('split-stale')).toContainText('The design changed after this list was made')
      await expect(dialog.getByTestId('split-stale-again')).toBeVisible()
      await expect(dialog.getByTestId('finish-needs-fresh')).toBeVisible()
      await expect(dialog.getByTestId('finish-create')).toBeDisabled()
      expect(await noHorizontalScroll(page)).toBe(true)
      await shoot(page, '#1416', 'finish-popup', `out-of-date-${name}`, async () => { await expect(dialog.getByTestId('split-stale')).toBeVisible() }, false)
    })
  }

  // #1503: a real design (140 requirements, warnings, 25 equal overlap notes) opens as "Nothing needs you"; every fold opens at every size
  test('#1503 finish dialog: nothing needs you, and the folds open at 360, the open foldable and desktop, light and dark', async ({ page }) => {
    const requirements = Array.from({ length: 140 }, (_, i) => ({
      id: `R${i + 1}`, text: `Requirement ${i + 1}: a fairly long sentence that has to wrap on a phone without a sideways scroll`, kind: 'data', screen: null, state: null,
      source: 'brief', ticket: i % 2 ? 't2' : 't1', verify: 'screenshot',
    }))
    const overlaps = Array.from({ length: 25 }, (_, i) => `overlap on "Picture ${i + 1}" at 360 px: the label overlaps the "Badge ${i + 1}" by ${i + 3} px`)
    const proposal = {
      ...PROPOSAL, requirements,
      tickets: PROPOSAL.tickets.map((t, i) => ({ ...t, requirements: requirements.filter((_, j) => j % 2 === (i === 0 ? 0 : 1)).map((r) => r.id) })),
      warnings: ['R12 has no clear owner: check the ticket that got it', 'Ticket t1 is large', 'Two screens share a name'],
      notes: [...overlaps, 't2: a criterion named [R9] of t1: replaced by the requirement\'s words'],
    }
    await stub(page, { screens: SCREENS.map((x) => screenOf(x.screen, x.status === 'not needed' ? 'not needed' : 'approved')), gate: { can_finish: true }, proposal })
    await page.goto(rp(`/design/${ISSUE}`))
    await page.getByTestId('finish-design').click()
    const dialog = page.getByTestId('finish-dialog')
    await expect(dialog.getByTestId('finish-needs-you')).toContainText('Nothing needs you')
    await expect(dialog.getByTestId('split-requirements')).toContainText('140 requirements, all have a ticket')
    await expect(dialog.getByTestId('requirement-R1')).toBeHidden() // closed: the list is folded
    const sizes = [{ name: '360', width: 360, height: 780 }, { name: 'foldable', width: 951, height: 669 }, { name: 'desktop', width: 1280, height: 860 }]
    for (const open of [false, true]) {
      if (open) {
        await dialog.getByTestId('split-requirements').locator('summary').click()
        await dialog.getByTestId('finish-please-check').locator('summary').click()
        await dialog.getByTestId('finish-notes').locator('summary').first().click()
        await dialog.getByTestId('finish-note-group').locator('summary').click()
        await expect(dialog.getByTestId('requirement-R1')).toBeVisible()
        await expect(dialog.getByTestId('finish-note-group')).toContainText('25 times')
      }
      for (const v of sizes) {
        for (const theme of THEMES) {
          await page.setViewportSize({ width: v.width, height: v.height })
          await page.emulateMedia({ colorScheme: theme })
          await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
          await expect(dialog.getByTestId('finish-needs-you')).toBeVisible()
          await expect.poll(() => noHorizontalScroll(page), { message: `no sideways scroll at ${v.name} ${theme}, folds ${open ? 'open' : 'closed'}` }).toBe(true) // the dialog lays out after the resize
          // a tap target on a phone and on a touch screen (the foldable is one in real life; this project has a mouse)
          if (v.width < 768 || (await page.evaluate(() => matchMedia('(pointer: coarse)').matches))) {
            for (const id of ['split-requirements', 'finish-please-check', 'finish-notes']) {
              await expect.poll(async () => (await dialog.getByTestId(id).locator('summary').first().boundingBox())?.height ?? 0, { message: `${id} summary height at ${v.name}` }).toBeGreaterThanOrEqual(43.5)
            }
          }
          await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
          const state = open ? 'folds-open' : 'folds-closed'
          const file = `finish-popup--${state}/${v.name}-${theme}.png`
          fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
          await page.screenshot({ path: path.join(SHOTS, file) })
          record({ requirement: '#1503', screen: 'finish-popup', state, viewport: v.name, theme, file })
        }
      }
    }
  })

  test('R51 first-run tour: each tour step', async ({ page }) => {
    await stub(page)
    await page.goto(rp(APPROVE))
    await expect(page.getByTestId('tour-button')).toHaveAttribute('data-highlighted', 'true') // the first run
    for (const n of [1, 2, 3, 4]) {
      await page.getByTestId('tour-button').click()
      for (let i = 1; i < n; i++) await page.getByTestId('tour-next').click()
      await expect(page.getByTestId('tour-count')).toHaveText(`${n} of 4`)
      const state = n === 1 ? 'each-tour-step' : `tour-step-${n}`
      await shoot(page, 'R51', 'first-run-tour', state, async () => {
        // the viewport change closes nothing, but the ring follows the part: wait for it to be placed
        await expect(page.getByTestId('tour-card')).toBeVisible()
      }, false)
      await page.keyboard.press('Escape')
      await expect(page.getByTestId('tour')).toHaveCount(0)
    }
  })

  test('R52 first-run tour: skipped', async ({ page }) => {
    await stub(page)
    await page.goto(rp(APPROVE))
    await page.getByTestId('tour-button').click()
    await page.getByTestId('tour-skip').click()
    await expect(page.getByText('Tour skipped. Replay it any time from Tour at the top.')).toBeVisible()
    await expect(page.getByTestId('tour-button')).toHaveAttribute('data-highlighted', 'false')
    await shoot(page, 'R52', 'first-run-tour', 'skipped', async () => { await expect(page.getByTestId('tour-button')).toBeVisible() }, false)
  })

  test('#1410 an option that was never reviewed says the review comes first', async ({ page }) => {
    const started: string[] = []
    await stub(page, { fields: NEVER, started })
    await page.goto(rp(APPROVE))
    await expect(page.getByTestId('notice-unreviewed')).toContainText('Option A was not reviewed yet. Run the review first')
    await expect(page.getByTestId('notice-run-review')).toContainText('Run review')
    await expect(page.getByTestId('approve-all')).toBeEnabled()
    await shoot(page, '#1410', 'approve-screens', 'never-reviewed', async () => { await expect(page.getByTestId('notice-unreviewed')).toBeVisible() })
    await page.getByTestId('notice-run-review').click()
    await expect.poll(() => started).toEqual(['review'])
  })

  test('#1410 the screenshots are being taken: Approve all is off, then on without a reload', async ({ page }) => {
    const live = await stub(page, { screens: unshot(SCREENS), fields: { ...NEVER, shots_status: 'running' } })
    await page.goto(rp(APPROVE))
    await expect(page.getByTestId('notice-shots-taking')).toContainText('Taking the screenshots, about a minute')
    await expect(page.getByTestId('approve-all')).toBeDisabled()
    await expect(page.getByTestId('notice-approve-without')).toBeDisabled()
    await expect(page.getByTestId('approve-card').first()).toHaveAttribute('data-kind', 'no-shot')
    await shoot(page, '#1410', 'approve-screens', 'taking-the-screenshots', async () => { await expect(page.getByTestId('notice-shots-taking')).toBeVisible() })
    live.screens = SCREENS.map((x) => ({ ...x }))
    live.fields = REVIEWED
    await expect(page.getByTestId('approve-all')).toBeEnabled() // the page polls: no reload
    await expect(page.getByTestId('approve-notice')).toHaveCount(0)
  })

  test('#1410 no screenshots, or taking them failed: the reason, Run review and Take screenshots', async ({ page }) => {
    const started: string[] = []
    await stub(page, { screens: unshot(SCREENS), fields: { ...REVIEWED, shots_status: 'failed', shots_error: 'the browser crashed' }, started })
    await page.goto(rp(APPROVE))
    await expect(page.getByTestId('notice-shots-missing')).toContainText('Taking the screenshots failed: the browser crashed')
    await expect(page.getByTestId('notice-run-review')).toBeVisible()
    await shoot(page, '#1410', 'approve-screens', 'screenshots-failed', async () => { await expect(page.getByTestId('notice-shots-missing')).toBeVisible() })
    await page.getByTestId('notice-take-shots').click()
    await expect.poll(() => started).toEqual(['screenshots'])
  })

  test('#1410 a failed approval keeps the server message in the line that stays', async ({ page }) => {
    const message = 'Board has no screenshots yet: run the review first, or take the screenshots'
    const live = await stub(page, { fields: REVIEWED, refuse: message })
    await page.goto(rp(APPROVE))
    await grid(page)
    live.screens = unshot(SCREENS) // what the list says after the refusal
    live.fields = { ...REVIEWED, shots_status: 'none' }
    await page.getByTestId('approve-all').click()
    await expect(page.getByTestId('approve-progress')).toContainText(`Approved 0 of 3. ${message}.`)
    await expect(page.getByTestId('approve-fail-actions').getByTestId('notice-take-shots')).toBeVisible()
    await expect(page.getByTestId('approve-fail-actions').getByTestId('notice-run-review')).toBeVisible()
    await shoot(page, '#1410', 'approve-screens', 'failed-approval', async () => { await expect(page.getByTestId('approve-progress')).toBeVisible() })
  })

  test('R65 on a phone: follow progress, approve a screen, open Finish', async ({ page }) => {
    await stub(page, { gate: { missing_shots: MISSING } })
    await page.setViewportSize({ width: 360, height: 780 })
    await page.goto(rp(APPROVE))
    await expect(page.getByTestId('step-counter')).toBeVisible()
    await grid(page)
    const card = page.getByTestId('approve-card').first()
    await card.getByTestId('card-approve').click()
    await expect(page.getByTestId('approve-card').first()).toHaveAttribute('data-kind', 'approved')
    await page.getByTestId('finish-design').click()
    await expect(page.getByTestId('finish-popup')).toBeVisible()
    expect(await noHorizontalScroll(page)).toBe(true)
  })
})
