// #996: every "Fix ›" of Before Finish opens the step where the item is fixed (from the current step and from another one),
// scrolls its section into view and flashes it; the same link twice works too. Approve opens while changes are open.
// The studio API is stubbed (a built option at v1, five proposed changes, a state with no screenshot, an open question).
import { expect, test, type Page } from '@playwright/test'
import { rp } from './helpers'

const ISSUE = 996
const MD = '# Saved searches\n<!-- has-ui: true -->\n\n## Goals\n- Find a ticket fast\n\n## Screens\n- **Board**: the list\n  - Empty\n\n## Open questions\n- Who may edit a saved search?\n'
const version = { id: 'v1', kind: 'build', from_version: null, job: 'j1', cost_usd: 1.2, summary: '', unreached: [], shots_checked: true, created_at: '2026-12-01T10:00:00Z' }
const pins = ['1', '2', '3', '4', '5'].map((id) => ({ id: `p${id}`, selector: '#main', rx: 0.5, ry: 0.5, text: `Change ${id}`, status: 'proposed', reason: '', created_at: '', source: 'you', screen: 'Board' }))
const screens = (approved: boolean) => [
  { screen: 'Board', status: approved ? 'approved' : 'has open items', reason: '', version: 'v1', open_items: approved ? 0 : 5, states: [{ state: 'default', file: 'b.png', reached: true, override: '' }] },
  { screen: 'Save dialog', status: 'not reviewed', reason: '', version: 'v1', open_items: 0, states: [{ state: 'default', file: '', reached: false, override: '' }] },
]

async function stub(page: Page, approveBodies: unknown[] = []) {
  let approved = false
  await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), (route) => {
    const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
    const json = (body: unknown) => route.fulfill({ json: body })
    if (route.request().method() === 'POST' && p.endsWith('/screens/approve')) {
      approveBodies.push(route.request().postDataJSON())
      approved = true
      return json({ screens: screens(true), version: 'v1' })
    }
    if (route.request().method() !== 'GET') return route.fulfill({ status: 405, json: { detail: 'stubbed' } })
    if (p === '') return json({ ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Saved searches', body: '', budget_usd: 5, spent_usd: 1, remaining_usd: 4, paused: false, jobs: [], options: [{ id: 'a', versions: ['v1'] }] })
    if (p === '/brief') return json({ markdown: MD, has_ui: true, approved: true, comment_url: null, demos_exist: true })
    if (p === '/options') return json({ rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Chips', direction: 'Saved searches as chips', round: 1 }] }], current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5 })
    if (p.endsWith('/screens')) return json({ screens: screens(approved), version: 'v1' })
    if (p.endsWith('/finish-gate')) {
      return json({ can_finish: false, review_version: 'v1', blockers: [], carried: 0, open_questions: 1, unapproved: [], missing_shots: [{ screen: 'Save dialog', state: 'default', why: 'The state was not reached' }] })
    }
    if (p.endsWith('/pins')) return json(approved ? [] : pins)
    if (/\/options\/a$/.test(p)) return json({ id: 'a', versions: [version], building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0 })
    if (p.endsWith('/chat')) return json({ messages: [], paused: false })
    if (p.includes('/demo/')) return route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>Demo</title><main><h1>Saved searches</h1></main>' })
    return route.fulfill({ status: 404, json: { detail: 'not stubbed' } })
  })
}

// each checklist row, the step it opens and the section it lands on
const FIXES = [
  { row: 'cl-questions', step: 'brief', section: 'open-questions' },
  { row: 'cl-screens', step: 'approve', section: 'approve-screens' },
  { row: 'cl-shots', step: 'approve', section: 'approve-screens' },
  { row: 'cl-changes', step: 'refine', section: 'changes-panel' },
] as const

test.describe('Approve and the Fix links', () => {
  test.skip(({ isMobile }) => isMobile, 'the checklist is a collapsed section on a phone')
  test.use({ viewport: { width: 1280, height: 700 } })

  test('Approve opens from the bar and the URL while five changes are open', async ({ page }) => {
    await stub(page)
    await page.goto(rp(`/design/${ISSUE}?step=approve`))
    await expect(page.getByTestId('approve-grid')).toBeVisible()
    await expect(page.getByTestId('step-locked')).toHaveCount(0)
    await page.getByTestId('step-refine').click()
    await expect(page.getByTestId('changes-panel')).toBeVisible()
    await page.getByTestId('step-approve').click()
    await expect(page.getByTestId('approve-grid')).toBeVisible()
  })

  for (const from of ['the current step', 'another step'] as const) {
    for (const f of FIXES) {
      test(`"Fix ›" on ${f.row} from ${from} opens ${f.step}, shows ${f.section}, and works twice`, async ({ page }) => {
        await stub(page)
        await page.goto(rp(`/design/${ISSUE}${from === 'another step' ? '?step=finish' : ''}`))
        const row = page.getByTestId(f.row)
        await expect(row).toContainText('Fix ›')
        await row.click()
        await expect(page).toHaveURL(new RegExp(`step=${f.step}`))
        const target = page.locator(`#${f.section}`)
        await expect(target).toBeInViewport()
        await expect(target).toHaveAttribute('data-focus-flash', '')
        // the same link again, from the top of the page: it scrolls back and flashes again
        await page.evaluate(() => window.scrollTo(0, 0))
        await row.click()
        await expect(target).toBeInViewport()
        await expect(target).toHaveAttribute('data-focus-flash', '')
      })
    }
  }

  test('Approve anyway lists the open changes, and approves with their ids once confirmed', async ({ page }) => {
    const bodies: unknown[] = []
    await stub(page, bodies)
    await page.goto(rp(`/design/${ISSUE}?step=approve`))
    const card = page.getByTestId('approve-card').first()
    await expect(card.getByTestId('card-open-changes')).toContainText('5 open changes')
    await card.getByTestId('card-approve-anyway').click()
    await expect(page.getByTestId('drop-change')).toHaveCount(5)
    expect(bodies).toEqual([])
    await page.getByTestId('drop-confirm').click()
    await expect.poll(() => bodies).toEqual([{ screen: 'Board', drop: ['p1', 'p2', 'p3', 'p4', 'p5'], batch: expect.any(String) }])
  })
})
