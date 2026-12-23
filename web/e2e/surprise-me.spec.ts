// Surprise me (#1147, design 976): the button on the Ideas page, a round (proposing, then the critic), the three cards, their
// evidence, Idea / Idea + run / Not this, 3 more, nothing new and a failed round. The surprise API answers from an in-memory
// stub (the server side is covered by server/tests/test_surprise.py); the thinking state is held with a promise, not a timer.
// Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'
import { shoot } from './spec-shots'

const SURPRISE = /\/api\/repos\/alpha\/surprise\/.*$/
const IDEAS = /\/api\/repos\/alpha\/ideas(\?.*)?$/

const evidence = [
  { kind: 'ticket', ref: '88', label: '#88 Sold-out items vanish from the feed' },
  { kind: 'file', ref: 'src/shop/feed.py', label: 'src/shop/feed.py' },
  { kind: 'run', ref: '91/1', label: 'run 91/1 failed on the restock import' },
  { kind: 'note', ref: 'repos/acme/shop/gotchas/restock-dates', label: 'Restock dates arrive as strings' },
]
const card = (n: number, size: string, title: string, over: Record<string, unknown> = {}) => ({
  id: `r1-${n}`, title, size,
  problem: `Shoppers who find a sold-out item cannot tell when to come back (${title.toLowerCase()}).`,
  shape: 'Read the restock date the feed already sends. Show it on the product card. Fall back to the current copy when it is missing.',
  risk: size === 'bold' ? 'high' : size === 'medium' ? 'medium' : 'low',
  risk_reason: size === 'bold' ? 'Touches checkout and the stock model.' : 'Read-only, behind the product card.',
  good: ['Fewer support questions', 'Reuses data that is already there'], bad: ['Dates slip when a supplier is late'], ugly: ['Two warehouses disagree and the date flips'],
  board: 'development', board_cost_usd: 4, evidence, ...over,
})
const CARDS = [card(1, 'small', 'Show a back-in-stock date'), card(2, 'medium', 'Email me when it is back'), card(3, 'bold', 'Waitlist with automatic reorder')]
const MORE = CARDS.map((c, i) => ({ ...c, id: `r2-${i + 1}`, title: `${c.title} (another way)` }))

const idea = (id: number, maturity: string, over: Record<string, unknown> = {}) => ({
  id, title: 'Show a back-in-stock date', maturity, status: 'active', tags: ['small'], source_kind: 'surprise', source_detail: '', brief: '', brief_versions: 1,
  notes: [], ticket_number: null, closed_reason: null, ready_suggested: false, ticket_numbers: [], total_cost_usd: 0.14, files: [], links: [], has_sketch: false,
  created_at: '2026-12-20T09:00:00Z', updated_at: '2026-12-20T09:00:00Z', ...over,
})

interface Stub {
  suggests: { focus: string; more: boolean }[]
  takes: { card: string; body: Record<string, unknown> }[]
  rejects: { card: string; reason: string }[]
  hold: boolean
  release: () => void
  mode: 'cards' | 'empty' | 'fail'
  runState: 'running' | 'queued'
}

async function stub(page: Page, opts: Partial<Pick<Stub, 'hold' | 'mode' | 'runState'>> = {}) {
  let release = () => {}
  const gate = new Promise<void>((resolve) => { release = resolve })
  const s: Stub = { suggests: [], takes: [], rejects: [], hold: opts.hold ?? false, release, mode: opts.mode ?? 'cards', runState: opts.runState ?? 'running' }
  await page.route(IDEAS, (route) => route.fulfill({ json: { ideas: [], starter_tags: ['ui', 'feature'] } }))
  await page.route(SURPRISE, async (route) => {
    const req = route.request()
    const tail = new URL(req.url()).pathname.replace('/api/repos/alpha/surprise', '')
    const json = (body: unknown, status = 200) => route.fulfill({ status, json: body })
    if (tail === '/estimate') return json({ cost_usd: 0.5, boards: [{ id: 'development', name: 'Development', median_cost_usd: 4 }] })
    if (tail === '/suggest') {
      const body = req.postDataJSON() as { focus: string; more: boolean }
      s.suggests.push(body)
      if (s.hold) await gate
      if (s.mode === 'fail') { s.mode = 'cards'; return json({ detail: 'error: the proposer call did not finish (agent_timeout). Nothing was saved. next: click Surprise me again', reason: 'model_failed' }, 502) }
      if (s.mode === 'empty') return json({ round: 0, cards: [], cost_usd: 0.21, empty: true, note: 'Nothing new to suggest: everything the model found is already open, an idea or turned down.' })
      return json({ round: body.more ? 2 : 1, cards: body.more ? MORE : CARDS, cost_usd: 0.42, empty: false, note: '' })
    }
    const m = /^\/cards\/(r\d+-\d+)\/(take|reject)$/.exec(tail)
    if (m && m[2] === 'take') {
      const body = req.postDataJSON() as Record<string, unknown>
      s.takes.push({ card: m[1], body })
      if (body.run) return json({ idea: idea(7, 'in_work', { ticket_number: 123 }), ticket: { number: 123, url: '', board: 'development' }, state: s.runState, warning: '' })
      return json({ idea: idea(7, 'spark'), ticket: null, state: 'saved', warning: '' })
    }
    if (m && m[2] === 'reject') {
      const body = req.postDataJSON() as { reason: string }
      s.rejects.push({ card: m[1], reason: body.reason })
      return json({ idea: idea(8, 'closed', { closed_reason: body.reason || null }) })
    }
    return json({ detail: 'not stubbed' }, 405)
  })
  return s
}

const dialog = (page: Page) => page.getByTestId('surprise-dialog')
const cards = (page: Page) => dialog(page).getByTestId('surprise-card')
const SHOWN = async (page: Page) => { await expect(cards(page).first()).toBeVisible(); await noHorizontalScroll(page) }

/** One violet button by the title opens the window; its first step asks for the focus and shows the price (D9). */
async function start(page: Page, focus = '') {
  await page.goto(rp('/ideas'))
  await page.getByTestId('surprise-open').click()
  if (focus) await page.getByLabel('Focus (optional)').fill(focus)
  await dialog(page).getByTestId('surprise-start').getByRole('button', { name: 'Surprise me' }).click()
}

test.describe('Surprise me', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('D9 the button by the title, then a window whose first step is the focus box and the price; nothing runs before the click', async ({ page }) => {
    const s = await stub(page)
    await page.goto(rp('/ideas'))
    await expect(page.getByLabel('Focus (optional)')).toHaveCount(0) // not on the page any more
    await page.getByTestId('surprise-open').click()
    await expect(page.getByLabel('Focus (optional)')).toHaveAttribute('placeholder', 'something for onboarding')
    await expect(page.getByTestId('surprise-cost')).toContainText('~$0.50 · runs only when you click')
    expect(s.suggests).toEqual([])
    await shoot(page, 'D9', 'surprise-me', 'three-cards-small-medium-bold-start', async () => { await expect(page.getByTestId('surprise-start')).toBeVisible(); await noHorizontalScroll(page) })
  })

  test('thinking: proposing, then the critic, and nothing else can be clicked', async ({ page }) => {
    const s = await stub(page, { hold: true })
    await start(page, 'something for onboarding')
    await expect(dialog(page).getByTestId('surprise-thinking')).toContainText('Proposing three features')
    await expect(dialog(page).getByTestId('surprise-thinking')).toContainText('a critic checks each card')
    expect(s.suggests).toEqual([{ focus: 'something for onboarding', more: false }])
    await shoot(page, 'R45', 'surprise-me', 'thinking', async () => { await expect(dialog(page).getByTestId('surprise-thinking')).toBeVisible(); await noHorizontalScroll(page) })
    s.release()
    await expect(cards(page)).toHaveCount(3)
  })

  test('R46 / R70 three cards: small, medium, bold, each with all its parts', async ({ page }) => {
    await stub(page)
    await start(page)
    await expect(cards(page)).toHaveCount(3)
    await expect(cards(page).evaluateAll((els) => els.map((e) => e.getAttribute('data-size')))).resolves.toEqual(['small', 'medium', 'bold'])
    const first = cards(page).first()
    await expect(first).toContainText('Problem.')
    await expect(first).toContainText('Shape.')
    await expect(first.getByTestId('card-critic')).toContainText('risk low')
    await expect(first.getByTestId('card-critic')).toContainText('Ugly')
    await expect(first.getByRole('button', { name: 'Idea + run · Development · ~$4' })).toBeVisible()
    await expect(dialog(page).getByTestId('surprise-round-cost')).toContainText('$0.42')
    await shoot(page, 'D20', 'surprise-me', 'three-cards-small-medium-bold', async () => { await SHOWN(page) })
    await shoot(page, 'D9', 'surprise-me', 'three-cards-small-medium-bold', async () => { await SHOWN(page) })
  })

  test('R47 a card’s evidence opens into linked items', async ({ page }) => {
    await stub(page)
    await start(page)
    const first = cards(page).first()
    await first.getByRole('button', { name: /Evidence · 4/ }).click()
    await expect(first.getByText('#88 Sold-out items vanish from the feed')).toBeVisible()
    await expect(first.getByRole('link', { name: 'run 91/1 failed on the restock import' })).toHaveAttribute('href', '/r/alpha/runs/91/1')
    await shoot(page, 'R47', 'surprise-me', 'a-card-s-evidence-opened', async () => { await expect(first.getByRole('link').first()).toBeVisible(); await noHorizontalScroll(page) })
  })

  test('R48 Idea keeps the card as a Spark idea', async ({ page }) => {
    const s = await stub(page)
    await start(page)
    await cards(page).first().getByRole('button', { name: 'Idea', exact: true }).click()
    await expect(cards(page).first().getByTestId('card-result')).toContainText('Saved as idea #7 · Spark')
    expect(s.takes).toEqual([{ card: 'r1-1', body: { run: false } }])
    await shoot(page, 'R48', 'surprise-me', 'idea-the-card-kept-as-a-spark-idea', async () => { await expect(cards(page).first().getByTestId('card-result')).toBeVisible(); await noHorizontalScroll(page) })
  })

  test('R49 Idea + run: In work → #123, running', async ({ page }) => {
    const s = await stub(page)
    await start(page)
    await cards(page).nth(1).getByRole('button', { name: /^Idea \+ run/ }).click()
    await expect(cards(page).nth(1).getByTestId('card-result')).toContainText('In work → #123 · running')
    expect(s.takes).toEqual([{ card: 'r1-2', body: { run: true } }])
    await shoot(page, 'R49', 'surprise-me', 'idea-run-the-idea-saved-its-ticket-on-th', async () => { await expect(cards(page).nth(1).getByTestId('card-result')).toBeVisible(); await noHorizontalScroll(page) })
  })

  test('R50 Idea + run queued when the board is at its run limit', async ({ page }) => {
    await stub(page, { runState: 'queued' })
    await start(page)
    await cards(page).nth(1).getByRole('button', { name: /^Idea \+ run/ }).click()
    await expect(cards(page).nth(1).getByTestId('card-result')).toContainText('In work → #123 · queued (the board is at its run limit)')
    await shoot(page, 'R50', 'surprise-me', 'idea-run-queued', async () => { await expect(cards(page).nth(1).getByTestId('card-result')).toBeVisible(); await noHorizontalScroll(page) })
  })

  test('R51 Not this saves a Closed idea with an optional reason', async ({ page }) => {
    const s = await stub(page)
    await start(page)
    await cards(page).nth(2).getByRole('button', { name: /Not this/ }).click()
    await cards(page).nth(2).getByLabel(/Why not/).fill('we already tried this')
    await cards(page).nth(2).getByRole('button', { name: 'Save as closed' }).click()
    await expect(cards(page).nth(2).getByTestId('card-result')).toContainText('It will not be proposed again')
    expect(s.rejects).toEqual([{ card: 'r1-3', reason: 'we already tried this' }])
    await shoot(page, 'R51', 'surprise-me', 'not-this-the-card-saved-as-a-closed-idea', async () => { await expect(cards(page).nth(2).getByTestId('card-result')).toBeVisible(); await noHorizontalScroll(page) })
  })

  test('R52 3 more asks again and never repeats the cards', async ({ page }) => {
    const s = await stub(page)
    await start(page)
    await expect(cards(page)).toHaveCount(3)
    await dialog(page).getByRole('button', { name: '3 more' }).click()
    await expect(cards(page).first()).toContainText('(another way)')
    expect(s.suggests.map((x) => x.more)).toEqual([false, true])
    await shoot(page, 'R52', 'surprise-me', '3-more', async () => { await SHOWN(page) })
  })

  test('a finished round survives closing the dialog, with its results', async ({ page }) => {
    const s = await stub(page)
    await start(page)
    await cards(page).first().getByRole('button', { name: 'Idea', exact: true }).click()
    await expect(cards(page).first().getByTestId('card-result')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(dialog(page)).toHaveCount(0)
    await page.getByTestId('surprise-open').click() // reopens on the last round
    await expect(cards(page)).toHaveCount(3)
    await expect(cards(page).first().getByTestId('card-result')).toBeVisible()
    expect(s.suggests).toHaveLength(1)
  })

  test('R53 nothing new to suggest', async ({ page }) => {
    await stub(page, { mode: 'empty' })
    await start(page)
    await expect(dialog(page).getByTestId('surprise-empty')).toContainText('Nothing new to suggest')
    await shoot(page, 'R53', 'surprise-me', 'nothing-new-to-suggest', async () => { await expect(dialog(page).getByTestId('surprise-empty')).toBeVisible(); await noHorizontalScroll(page) })
  })

  test('R54 failed: the reason, and Try again runs a new round', async ({ page }) => {
    const s = await stub(page, { mode: 'fail' })
    await start(page)
    await expect(dialog(page).getByTestId('surprise-failed')).toContainText('Nothing was saved')
    await shoot(page, 'R54', 'surprise-me', 'failed', async () => { await expect(dialog(page).getByTestId('surprise-failed')).toBeVisible(); await noHorizontalScroll(page) })
    await dialog(page).getByRole('button', { name: 'Try again' }).click()
    await expect(cards(page)).toHaveCount(3)
    expect(s.suggests).toHaveLength(2)
  })

  test('R55 phone: a full-screen sheet with the cards stacked and 44 px buttons', async ({ page }) => {
    await stub(page)
    await page.setViewportSize({ width: 360, height: 780 })
    await start(page)
    await expect(cards(page)).toHaveCount(3)
    // layout sizes (offsetWidth / offsetHeight), which the dialog's opening zoom does not change
    expect(await dialog(page).evaluate((e) => (e as HTMLElement).offsetWidth)).toBe(360)
    const idea = cards(page).first().getByRole('button', { name: 'Idea', exact: true })
    expect(await idea.evaluate((e) => (e as HTMLElement).offsetHeight)).toBeGreaterThanOrEqual(44)
    const tops = await cards(page).evaluateAll((els) => els.map((e) => (e as HTMLElement).offsetTop))
    expect(tops[1]).toBeGreaterThan(tops[0]) // stacked, not side by side
    await shoot(page, 'R55', 'surprise-me', 'phone', async () => { await SHOWN(page) })
  })
})
