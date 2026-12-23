// Move to Triage (#1146, design 976): the dialog on the idea page. The idea API answers from an in-memory stub (server
// side: server/tests/test_idea_triage.py). Screenshots (360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'
import { shoot } from './spec-shots'

const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64')
const API = /\/api\/repos\/alpha\/ideas\/7(\/[^?]*)?(\?.*)?$/
const BRIEF = '## Problem\nShoppers lose their cart when they log in on another device.\n\n## Scope\nCart items and quantities only.\n\n## Open questions\n- Which wins when quantities differ?\n- How long is a guest cart kept?\n- Should a banner say the carts were merged?'

const QUESTIONS = [
  { text: 'Which wins when quantities differ?', choice: 'ask', answer: '', constraint: '', ticket: 0 },
  { text: 'How long is a guest cart kept?', choice: 'ask', answer: '', constraint: '', ticket: 0 },
  { text: 'Should a banner say the carts were merged?', choice: 'ask', answer: '', constraint: '', ticket: 0 },
]
const ONE = { title: 'Saved carts survive logging in on another device', body: '## Problem\nShoppers lose their cart when they log in on another device.\n\n## Scope\nCart items and quantities only.', tags: ['feature'], blocked_by: [] }
const SEVERAL = [
  { title: 'Store the cart on the account', body: '## Goal\nKeep the cart server-side.\n- cart items\n- quantities', tags: ['feature'], blocked_by: [] },
  { title: 'Merge the guest cart at login', body: '## Goal\nMerge by timestamp.\n- merge rule\n- tests', tags: ['feature'], blocked_by: [0] },
  { title: 'Show the merged cart on the phone', body: '## Goal\nThe phone shows the merged cart.\n- layout', tags: ['feature', 'ui'], blocked_by: [1] },
]

interface Stub { idea: Record<string, unknown>; sent: unknown[]; requests: string[]; failNext: boolean }

async function stub(page: Page, opts: { images?: boolean } = {}) {
  const s: Stub = {
    sent: [], requests: [], failNext: false,
    idea: {
      id: 7, title: ONE.title, maturity: 'ready', status: 'active', tags: ['feature'], source_kind: 'page', source_detail: '', brief: BRIEF, brief_versions: 1,
      notes: [{ id: 1, text: ONE.title, via: 'page', created_at: '2026-12-18T09:00:00Z' }], ticket_number: null, closed_reason: null, ready_suggested: false, ticket_numbers: [],
      ticket_state: null, ticket_closed_unmerged: false, total_cost_usd: 0,
      files: opts.images ? [{ id: 1, name: 'checkout-flow.png', mime: 'image/png', size: 1200, is_image: true, created_at: '2026-12-18T09:00:00Z' }] : [],
      links: [], has_sketch: false, created_at: '2026-12-18T09:00:00Z', updated_at: '2026-12-18T09:00:00Z',
    },
  }
  await page.route(API, async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const tail = /ideas\/7(\/[^?]*)?/.exec(url.pathname)?.[1] ?? ''
    const json = (body: unknown, status = 200) => route.fulfill({ status, json: body })
    s.requests.push(`${req.method()} ${tail}${url.search}`)
    if (tail === '' && req.method() === 'GET') return json(s.idea)
    if (tail === '/brief/versions') return json({ versions: [{ version: 1, text: BRIEF, by: 'ai', created_at: '2026-12-18T09:00:00Z' }] })
    if (/^\/files\/\d+$/.test(tail) || tail === '/sketch.png') return route.fulfill({ status: 200, contentType: 'image/png', body: PNG })
    if (tail === '/sketch') return json({ scene: [], has_png: false, drawing: false, ops_id: 0, ops: [] })
    if (tail === '/triage/preview') {
      const images = opts.images ? [{ file_id: 1, name: 'checkout-flow.png' }] : []
      return json({ one: ONE, several: url.searchParams.get('split') ? SEVERAL : [], split_error: '', questions: QUESTIONS, images, cost_usd: 0 })
    }
    if (tail === '/triage' && req.method() === 'POST') {
      const body = req.postDataJSON() as { tickets: { title: string }[] }
      s.sent.push(body)
      if (s.failNext) { s.failNext = false; return json({ detail: 'GitHub failed: API rate limit exceeded for this token. Nothing was created; the brief is unchanged. next: try again', reason: 'github_failed' }, 502) }
      const numbers = body.tickets.map((_, i) => 101 + i)
      Object.assign(s.idea, { maturity: 'in_work', ticket_number: numbers[0], ticket_numbers: numbers })
      return json({ tickets: body.tickets.map((t, i) => ({ number: numbers[i], title: t.title, url: '', tags: [] })), umbrella: numbers.length > 1 ? 110 : null, warnings: [] })
    }
    return json({ detail: 'not stubbed' }, 405)
  })
  return s
}

/** #1379: Open Triage leads to the Triage list of the idea's repo (it was /r/<repo>/triage, a 404). */
async function openTriage(page: Page) {
  await dialog(page).getByRole('button', { name: 'Open Triage' }).click()
  await expect(page).toHaveURL(/\/triage\?repo=alpha$/)
  await expect(page.getByTestId('triage-subtitle')).toBeVisible()
}

const dialog = (page: Page) => page.getByTestId('triage-dialog')
async function openDialog(page: Page) {
  await page.goto(rp('/ideas/7'))
  await page.getByRole('button', { name: 'Move to Triage' }).click()
  await expect(dialog(page).getByLabel('Title')).toBeVisible()
}

test.describe('Move to Triage', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R56 issue preview: nothing is sent before the click, images and the link back are in the text', async ({ page }) => {
    const s = await stub(page, { images: true })
    await openDialog(page)
    await expect(dialog(page).getByTestId('triage-images')).toContainText('Images attached (1)')
    await dialog(page).getByRole('tab', { name: 'preview' }).click()
    await expect(dialog(page).getByTestId('triage-preview-text')).toContainText('Idea #7 in mifal')
    expect(s.sent).toEqual([])
    await shoot(page, 'R56', 'move-to-triage', 'issue-preview', async () => { await expect(dialog(page).getByTestId('triage-preview-text')).toBeVisible(); await noHorizontalScroll(page) })
  })

  test('D20 Move to Triage starts with its open questions closed, in a window up to 1120 px wide', async ({ page }) => {
    await stub(page)
    await openDialog(page)
    await expect(dialog(page).getByTestId('triage-status')).toContainText('3 open')
    await expect(dialog(page).getByTestId('triage-question')).toHaveCount(0)
    await expect(dialog(page).getByRole('button', { name: 'Review' })).toHaveAttribute('aria-expanded', 'false')
    await shoot(page, 'D20', 'move-to-triage', 'questions-closed', async () => {
      await expect(dialog(page).getByTestId('triage-body')).toBeVisible()
      await noHorizontalScroll(page)
      if ((page.viewportSize()?.width ?? 0) >= 1280) await expect.poll(async () => Math.round((await dialog(page).boundingBox())?.width ?? 0)).toBeLessThanOrEqual(1120)
    })
  })

  test('R57 open questions: Answer, Ask me when it runs or Coder decides', async ({ page }) => {
    const s = await stub(page)
    await openDialog(page)
    await dialog(page).getByRole('button', { name: 'Review' }).click()
    const cards = dialog(page).getByTestId('triage-question')
    await expect(cards).toHaveCount(3)
    await cards.nth(0).getByRole('radio', { name: 'Answer' }).click()
    await cards.nth(0).getByLabel(/Answer to/).fill('The newer cart')
    await cards.nth(1).getByRole('radio', { name: 'Coder decides' }).click()
    await cards.nth(1).getByLabel(/Constraint for/).fill('at most 30 days')
    await expect(cards.nth(2)).toHaveAttribute('data-choice', 'ask')
    await shoot(page, 'R57', 'move-to-triage', 'open-questions-answer-ask-me-when-it-run', async () => { await expect(cards.nth(2)).toBeVisible(); await noHorizontalScroll(page) })
    await page.setViewportSize({ width: 1280, height: 860 })
    await dialog(page).getByTestId('triage-create').click()
    await expect(dialog(page).getByTestId('triage-created')).toBeVisible()
    const sent = s.sent[0] as { questions: { choice: string; answer: string; constraint: string }[] }
    expect(sent.questions.map((q) => [q.choice, q.answer, q.constraint])).toEqual([['answer', 'The newer cart', ''], ['coder', '', 'at most 30 days'], ['ask', '', '']])
  })

  test('R58 one ticket: Create makes one issue and the idea is In work', async ({ page }) => {
    const s = await stub(page)
    await openDialog(page)
    await expect(dialog(page).getByTestId('triage-create')).toHaveText('Create issue')
    await shoot(page, 'R58', 'move-to-triage', 'one-ticket', async () => { await expect(dialog(page).getByTestId('triage-create')).toBeVisible(); await noHorizontalScroll(page) })
    await page.setViewportSize({ width: 1280, height: 860 })
    await dialog(page).getByTestId('triage-create').click()
    await expect(dialog(page).getByTestId('triage-created')).toContainText('The idea is now In work → #101')
    expect(s.sent).toHaveLength(1)
    await openTriage(page)
  })

  test('R59 several tickets: the AI split runs only when asked for', async ({ page }) => {
    const s = await stub(page)
    await openDialog(page)
    expect(s.requests.some((r) => r.includes('split=true'))).toBe(false)
    await dialog(page).getByRole('radio', { name: /Several tickets/ }).click()
    await expect(dialog(page).getByTestId('triage-ticket')).toHaveCount(3)
    await expect(dialog(page).getByTestId('triage-create')).toHaveText('Create 3 issues')
    await shoot(page, 'R59', 'move-to-triage', 'several-tickets', async () => { await expect(dialog(page).getByTestId('triage-ticket').first()).toBeVisible(); await noHorizontalScroll(page) })
    await page.setViewportSize({ width: 1280, height: 860 })
    await dialog(page).getByTestId('triage-create').click()
    await expect(dialog(page).getByTestId('triage-created')).toContainText('3 issues created on Triage')
    await openTriage(page)
  })

  test('R60 created: the tickets, Triage chip and the idea In work', async ({ page }) => {
    await stub(page)
    await openDialog(page)
    await dialog(page).getByRole('radio', { name: /Several tickets/ }).click()
    await expect(dialog(page).getByTestId('triage-ticket')).toHaveCount(3)
    await dialog(page).getByTestId('triage-create').click()
    await expect(dialog(page).getByTestId('triage-created')).toContainText('3 issues created on Triage')
    await expect(dialog(page).getByTestId('triage-created')).toContainText('under umbrella #110')
    await shoot(page, 'R60', 'move-to-triage', 'created', async () => { await expect(dialog(page).getByTestId('triage-created')).toBeVisible(); await noHorizontalScroll(page) })
    await dialog(page).getByRole('button', { name: 'Back to the idea' }).click()
    await expect(page.getByTestId('stepper-in_work')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByRole('button', { name: 'Move to Triage' })).toHaveCount(0)
  })

  test('R61 GitHub failed: the dialog stays, nothing is lost, and Try again works', async ({ page }) => {
    const s = await stub(page)
    s.failNext = true
    await openDialog(page)
    await dialog(page).getByLabel('Title').fill('A title I edited')
    await dialog(page).getByTestId('triage-create').click()
    await expect(dialog(page).getByTestId('triage-error')).toContainText('GitHub failed')
    await expect(dialog(page).getByLabel('Title')).toHaveValue('A title I edited')
    await expect(page.getByTestId('stepper-ready')).toHaveAttribute('aria-checked', 'true')
    await shoot(page, 'R61', 'move-to-triage', 'github-failed', async () => { await expect(dialog(page).getByTestId('triage-error')).toBeVisible(); await noHorizontalScroll(page) })
    await page.setViewportSize({ width: 1280, height: 860 })
    await dialog(page).getByRole('button', { name: 'Try again' }).click()
    await expect(dialog(page).getByTestId('triage-created')).toBeVisible()
    expect(s.sent).toHaveLength(2)
  })
})
