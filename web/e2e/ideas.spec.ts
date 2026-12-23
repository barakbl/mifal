// The Ideas page and the quick capture (#1143, design 976): capture from the page box and the header, instant search,
// filters and grouping, 200 ideas, the phone tabs, and the logo that opens the page.
// The list API answers from an in-memory stub (the server side is covered by server/tests/test_idea_api.py); one test
// goes through the real API. Screenshots (360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import { expect, test, type Page } from '@playwright/test'
import { api, noHorizontalScroll, rp, wp } from './helpers'
import { shoot } from './spec-shots'

const STARTER = ['ui', 'feature', 'architecture', 'app', 'infra', 'bug', 'research']
const API = /\/api\/repos\/alpha\/ideas(\/\d+)?(\?.*)?$/

interface StubIdea {
  id: number; title: string; maturity: string; status: string; tags: string[]; source_kind: string; source_detail: string; brief: string
  brief_versions: number; notes: { id: number; text: string; via: string; created_at: string }[]; ticket_number: number | null
  closed_reason: string | null; ready_suggested: boolean; created_at: string; updated_at: string
}

const idea = (id: number, title: string, over: Partial<StubIdea> = {}): StubIdea => ({
  id, title, maturity: 'spark', status: 'active', tags: [], source_kind: 'page', source_detail: '', brief: '', brief_versions: 0,
  notes: [{ id, text: title, via: 'page', created_at: '2026-12-18T09:00:00Z' }], ticket_number: null, closed_reason: null, ready_suggested: false,
  created_at: '2026-12-18T09:00:00Z', updated_at: '2026-12-18T09:00:00Z', ...over,
})

const FEW = [
  idea(1, 'Saved carts should survive logging out on another device', { tags: ['feature'] }),
  idea(2, 'Dark mode for the order confirmation emails?', { tags: ['ui'], source_kind: 'header' }),
  idea(3, 'One-tap reorder from the order history', { maturity: 'shaping', tags: ['feature', 'ui'], source_kind: 'telegram' }),
  idea(4, 'Move image resizing out of the request path', { maturity: 'shaping', tags: ['architecture', 'infra'], status: 'needs_you', source_kind: 'cli', ready_suggested: true }),
  idea(5, 'Rate-limit the coupon endpoint', { maturity: 'ready', tags: ['infra', 'bug'] }),
  idea(6, 'Address autocomplete at checkout', { maturity: 'in_work', tags: ['feature', 'ui'], ticket_number: 123 }),
  idea(7, 'Wishlist sharing with friends and family', { maturity: 'in_work', tags: ['feature'], ticket_number: 124, status: 'parked' }),
  idea(8, 'Loyalty points on every order', { maturity: 'closed', tags: ['feature'] }),
]

/** An in-memory ideas API for the repo `alpha`. `failCreate`, `failPatch`: the next saves answer 500. */
async function stub(page: Page, initial: StubIdea[]) {
  const state = { ideas: initial.map((i) => ({ ...i })), failCreate: false, failPatch: false, created: [] as unknown[], lists: 0, patches: [] as unknown[], deletes: [] as number[] }
  await page.route(API, async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const id = Number(/ideas\/(\d+)/.exec(url.pathname)?.[1])
    if (req.method() === 'GET') {
      state.lists += 1
      return route.fulfill({ json: { ideas: [...state.ideas].sort((a, b) => b.id - a.id), starter_tags: STARTER } })
    }
    if (req.method() === 'POST') {
      const body = req.postDataJSON() as { text: string; source_kind: string }
      state.created.push(body)
      if (state.failCreate) return route.fulfill({ status: 500, json: { detail: 'The server could not save it' } })
      const suggested = /button|screen|phone/i.test(body.text) ? ['ui', 'bug'] : []
      const made = idea(1000 + state.ideas.length, body.text.split('\n')[0], { tags: suggested, source_kind: body.source_kind })
      state.ideas.push(made)
      return route.fulfill({ status: 201, json: { idea: made, suggested_tags: suggested } })
    }
    if (req.method() === 'DELETE') {
      state.deletes.push(id)
      state.ideas = state.ideas.filter((i) => i.id !== id)
      return route.fulfill({ status: 204 })
    }
    if (req.method() === 'PATCH') {
      const body = req.postDataJSON() as { tags?: string[]; maturity?: string }
      state.patches.push(body)
      if (state.failPatch) return route.fulfill({ status: 500, json: { detail: 'The server could not save the move' } })
      const hit = state.ideas.find((i) => i.id === id)
      if (hit && body.tags) hit.tags = body.tags
      if (hit && body.maturity) hit.maturity = body.maturity
      return route.fulfill({ json: hit })
    }
    return route.fulfill({ status: 405, json: { detail: 'not stubbed' } })
  })
  return state
}

const cards = (page: Page) => page.getByTestId('idea-card')
const search = (page: Page) => page.getByLabel('Search ideas')
const open = async (page: Page) => { await page.goto(rp('/ideas')); await expect(page.getByRole('heading', { name: 'Ideas', level: 1 })).toBeVisible() }

test.describe('ideas', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('Any screen · m mifal → Ideas page', async ({ page }) => {
    await stub(page, FEW)
    await page.goto(wp())
    await page.locator('header a[data-action="nav"]').click()
    await expect(page).toHaveURL(new RegExp(`${rp('/ideas')}$`))
    await expect(page.getByTestId('capture-box')).toBeVisible()
  })

  test('D10 empty: five columns, a ghost note and Surprise me', async ({ page }) => {
    await stub(page, [])
    await open(page)
    await expect(page.getByTestId('idea-column')).toHaveCount(5)
    await expect(page.getByTestId('ideas-empty')).toContainText('Your first idea lands here')
    await expect(page.getByTestId('ideas-empty')).toContainText('No idea yet? Surprise me')
    await expect(page.getByTestId('idea-column').nth(4)).toContainText('Closed ideas stay searchable')
    await shoot(page, 'D10', 'ideas-page', 'empty', async () => { await expect(page.getByTestId('ideas-empty')).toBeVisible() })
  })

  test('D1 D2 D3 a few ideas: five columns of sticky notes with counts, colors, foot and a shredder button only on notes without a ticket', async ({ page }) => {
    await stub(page, FEW)
    await open(page)
    await expect(cards(page)).toHaveCount(8) // Closed counts, and is shown
    const columns = page.getByTestId('idea-column')
    await expect(columns).toHaveText([/Spark/, /Shaping/, /Ready/, /In work/, /Closed/])
    await expect(columns.nth(4).getByTestId('column-count')).toHaveText('1')
    const dark = cards(page).filter({ hasText: 'Dark mode for the order confirmation emails?' })
    await expect(dark).toContainText('#ui')
    await expect(dark).toHaveAttribute('data-color', 'pink')
    await expect(dark.getByRole('img', { name: /Captured from/ })).toBeVisible()
    await expect(cards(page).filter({ hasText: 'Saved carts' })).toHaveAttribute('data-color', 'yellow')
    await expect(cards(page).filter({ hasText: 'Saved carts' }).getByRole('img', { name: /Captured from/ })).toHaveCount(0) // the page: no icon
    await expect(cards(page).filter({ hasText: 'Address autocomplete' })).toContainText('#123')
    await expect(cards(page).filter({ hasText: 'Move image resizing' })).toContainText('Ready?')
    await expect(cards(page).filter({ hasText: 'Loyalty points' })).toHaveAttribute('data-closed', 'true')
    await expect(cards(page).first().getByRole('button')).toHaveCount(0) // the shredder is beside a note, not in it
    await expect(page.getByRole('button', { name: /^Shred “/ })).toHaveCount(6) // not on the two In work notes
    await expect(page.getByTestId('board-hint')).toContainText('Drag a note')
    const ready = async () => { await expect(cards(page).first()).toBeVisible() }
    await shoot(page, 'D1', 'ideas-page', 'a-few-ideas', ready)
    await shoot(page, 'D2', 'ideas-page', 'a-few-ideas', ready)
    await shoot(page, 'D3', 'ideas-page', 'a-few-ideas', ready)
  })

  test('D7 many notes: 40 per column, Show more, the column scrolls, no horizontal scroll', async ({ page }) => {
    const many = Array.from({ length: 200 }, (_, i) => idea(i + 1, `Idea number ${i + 1} about ${i % 2 ? 'checkout' : 'search'}`, {
      maturity: i < 50 ? 'spark' : ['shaping', 'ready', 'in_work', 'closed'][i % 4], tags: [STARTER[i % STARTER.length]],
    }))
    const state = await stub(page, many)
    await open(page)
    const spark = page.getByTestId('idea-column').first()
    await expect(spark.getByTestId('idea-card')).toHaveCount(40)
    await expect(spark.getByTestId('show-more')).toHaveText('Show 10 more')
    const box = await spark.boundingBox()
    expect(box!.height).toBeLessThanOrEqual(page.viewportSize()!.height * 0.72 + 120) // the column does not grow with its notes
    await spark.getByTestId('show-more').click()
    await expect(spark.getByTestId('idea-card')).toHaveCount(50)
    await search(page).fill('checkout')
    await expect(page.getByTestId('match-line')).toContainText('ideas match')
    await search(page).fill('')
    expect(state.lists).toBe(1) // search never asks the server again
    expect(await noHorizontalScroll(page)).toBe(true)
    await shoot(page, 'D7', 'ideas-page', 'many-notes', async () => { await expect(cards(page).first()).toBeVisible() })
  })

  test('D8 filtered and grouped: tag chips with counts, a match line with Clear, marks, Group by status has Closed', async ({ page }) => {
    await stub(page, FEW)
    await open(page)
    const phone = (page.viewportSize()?.width ?? 1000) < 768
    if (phone) await page.getByTestId('filters-button').click()
    await expect(page.getByTestId('tag-chip-feature')).toContainText('5')
    await page.getByTestId('tag-chip-feature').click()
    await expect(cards(page)).toHaveCount(5)
    await expect(page.getByTestId('match-line')).toContainText('5 ideas match')
    await page.getByLabel('Group by').selectOption('status')
    await expect(page.getByTestId('idea-column')).toHaveText([/Active/, /Needs you/, /Parked/, /Closed/])
    await expect(page.getByTestId('board-hint')).toContainText('Drag works when grouped by maturity')
    await page.getByLabel('Group by').selectOption('tag')
    await expect(page.getByTestId('idea-column').first()).toBeVisible()
    await page.getByLabel('Group by').selectOption('maturity')
    await search(page).fill('carts')
    await expect(cards(page)).toHaveCount(1)
    await expect(cards(page).locator('mark').first()).toHaveText(/carts/i)
    await search(page).fill('')
    await page.getByLabel('Group by').selectOption('status')
    await shoot(page, 'D8', 'ideas-page', 'filtered-or-grouped-by-maturity-status-a', async () => { await expect(cards(page).first()).toBeVisible() })
  })

  test('D10 no match: save it as an idea, ask instead, clear the search', async ({ page }) => {
    await stub(page, FEW)
    await open(page)
    await search(page).fill('zzzz nothing')
    const none = page.getByTestId('ideas-no-matches')
    await expect(none).toBeVisible()
    await expect(none.getByRole('button', { name: /Save “zzzz nothing” as an idea/ })).toBeVisible()
    await expect(none.getByRole('button', { name: 'Ask instead' })).toBeVisible()
    await shoot(page, 'D10', 'ideas-page', 'no-match', async () => { await expect(none).toBeVisible() })
    await none.getByRole('button', { name: 'Clear search' }).click()
    await expect(cards(page)).toHaveCount(8)
  })

  test('D8 at 360 a search opens the first column with a result', async ({ page }) => {
    await stub(page, FEW)
    await page.setViewportSize({ width: 360, height: 780 })
    await open(page)
    await search(page).fill('image resizing')
    await expect(cards(page)).toHaveCount(1)
    await expect(page.getByTestId('tab-shaping')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('tab-spark')).toHaveAttribute('aria-selected', 'false')
  })

  test('360: both the board and the idea page do not scroll sideways, buttons are 44 px high, tabs carry counts', async ({ page }) => {
    await stub(page, FEW)
    await page.setViewportSize({ width: 360, height: 780 })
    await open(page)
    await expect(page.getByTestId('tab-spark')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('tab-spark')).toContainText('2')
    const button = page.getByTestId('filters-button')
    await expect(button.locator('svg.lucide-search')).toHaveCount(0)
    for (const el of [button, page.getByTestId('tab-shaping'), search(page), page.getByRole('button', { name: /Surprise me/ }).first(), page.getByRole('button', { name: 'Save', exact: true })]) {
      expect((await el.boundingBox())!.height).toBeGreaterThanOrEqual(43.5)
    }
    expect(await noHorizontalScroll(page)).toBe(true)
    // the header quick add must not squeeze the repo switcher (it was 22 px wide at 360)
    expect((await page.getByTestId('repo-switcher').boundingBox())!.width).toBeGreaterThanOrEqual(44)
  })

  test('D11 the page box saves with Enter and says Saved to Spark with colored suggested tags that toggle', async ({ page }) => {
    const state = await stub(page, FEW)
    await open(page)
    const box = page.getByLabel('New idea')
    await box.fill('Fix the broken button on the phone screen')
    await box.press('Enter')
    const saved = page.getByTestId('idea-saved')
    await expect(saved).toContainText('Saved to Spark.')
    await expect(saved).toContainText('#ui')
    await expect(saved.getByRole('link', { name: 'Open idea' })).toBeVisible()
    await expect(box).toHaveValue('')
    await expect(cards(page).filter({ hasText: 'Fix the broken button' })).toHaveCount(1)
    expect(state.created).toEqual([{ text: 'Fix the broken button on the phone screen', source_kind: 'page' }])
    await saved.getByRole('button', { name: '#bug' }).click()
    await expect.poll(() => state.patches).toEqual([{ tags: ['ui'] }])
    await shoot(page, 'D11', 'ideas-page', 'saved', async () => { await expect(saved).toBeVisible() })
  })

  test('a failed save shows the error under the box and keeps the text', async ({ page }) => {
    const state = await stub(page, FEW)
    state.failCreate = true
    await open(page)
    const box = page.getByLabel('New idea')
    await box.fill('My careful idea')
    await box.press('Enter')
    await expect(page.getByRole('alert')).toContainText('The server could not save it')
    await expect(box).toHaveValue('My careful idea')
    await shoot(page, 'D11', 'ideas-page', 'save-error', async () => { await expect(page.getByRole('alert')).toBeVisible() })
  })

  test('D12 the header quick add is a popover under + Idea (a card under the header at 360) and keeps the text on an error', async ({ page }) => {
    const state = await stub(page, FEW)
    await page.goto(wp())
    await page.getByTestId('quick-add-idea').click()
    const popover = page.getByTestId('quick-add-popover')
    const field = page.getByLabel('New idea')
    await expect(field).toBeVisible()
    await field.fill('Quick one from the board')
    await shoot(page, 'D12', 'quick-capture', 'header-quick-add-from-another-page', async () => {
      await expect(field).toBeVisible()
      const under = async () => {
        const box = (await popover.boundingBox())!
        const btn = (await page.getByTestId('quick-add-idea').boundingBox())!
        return box.y >= btn.y + btn.height - 1 // under the button, not centered over the page
      }
      await expect.poll(under).toBe(true)
      if ((page.viewportSize()?.width ?? 1000) < 768) {
        const save = page.getByRole('button', { name: 'Save', exact: true })
        await expect.poll(async () => (await save.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44)
      } else {
        await expect.poll(async () => Math.round((await popover.boundingBox())?.width ?? 0)).toBe(340)
      }
    })
    state.failCreate = true
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('The server could not save it')
    await expect(field).toHaveValue('Quick one from the board')
    state.failCreate = false
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(field).toHaveCount(0)
    await expect(page.getByTestId('idea-saved')).toContainText('Saved to Spark.')
    expect(state.created.at(-1)).toEqual({ text: 'Quick one from the board', source_kind: 'header' })
  })

  test('through the real API: stored per repo, first note kept as written, tags suggested, searchable', async ({ page, request }) => {
    const text = `Real API idea ${Date.now().toString(36)}\nsecond line, kept as written`
    const created = await request.post(`${api()}/ideas`, { data: { text, source_kind: 'cli' } })
    expect(created.status(), await created.text()).toBe(201)
    const body = await created.json()
    expect(body.idea.notes[0].text).toBe(text)
    const note = await request.post(`${api()}/ideas/${body.idea.id}/notes`, { data: { text: 'a later note' } })
    expect(note.status()).toBe(201)
    const other = await (await request.get(`${api('beta')}/ideas?q=${encodeURIComponent('Real API idea')}`)).json()
    expect(other.ideas).toEqual([]) // ideas never cross repos
    await open(page)
    await search(page).fill('later note')
    await expect(cards(page).filter({ hasText: body.idea.title })).toHaveCount(1)
  })

  test('D4 D5 D6 a note moved with the mouse and with the keyboard is in its new column after a reload', async ({ page }) => {
    await stub(page, FEW)
    await page.setViewportSize({ width: 1280, height: 860 })
    await open(page)
    const col = (id: string) => page.locator(`[data-testid="idea-column"][data-group="${id}"]`)
    const note = (title: string) => cards(page).filter({ hasText: title })
    // mouse: Spark -> Shaping
    const saved = note('Saved carts should survive')
    const from = (await saved.boundingBox())!
    const to = (await col('shaping').boundingBox())!
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2)
    await page.mouse.down()
    await page.mouse.move(to.x + to.width / 2, to.y + 120, { steps: 12 })
    await expect(col('shaping')).toHaveAttribute('data-over', 'true') // the column lights up
    await page.mouse.up()
    await expect(col('shaping').getByTestId('idea-card').filter({ hasText: 'Saved carts' })).toHaveCount(1)
    await expect(page.getByText(/Moved “Saved carts.*” to Shaping/).first()).toBeVisible()
    // keyboard: Alt + → moves Dark mode one column, keeps the focus and announces it
    await note('Dark mode').focus()
    await page.keyboard.press('Alt+ArrowRight')
    await expect(col('shaping').getByTestId('idea-card').filter({ hasText: 'Dark mode' })).toHaveCount(1)
    await expect(note('Dark mode')).toBeFocused()
    await expect(page.getByTestId('move-announcer')).toContainText('Moved “Dark mode')
    await page.reload()
    await expect(col('shaping').getByTestId('idea-card').filter({ hasText: 'Saved carts' })).toHaveCount(1)
    await expect(col('shaping').getByTestId('idea-card').filter({ hasText: 'Dark mode' })).toHaveCount(1)
  })

  test('a failed save puts the note back and says why', async ({ page }) => {
    const state = await stub(page, FEW)
    await page.setViewportSize({ width: 1280, height: 860 })
    await open(page)
    state.failPatch = true
    const dark = cards(page).filter({ hasText: 'Dark mode' })
    await dark.focus()
    await page.keyboard.press('Alt+ArrowRight')
    await expect(page.getByText(/Could not move “Dark mode.*It is back in Spark/).first()).toBeVisible()
    await expect(page.locator('[data-testid="idea-column"][data-group="spark"]').getByTestId('idea-card').filter({ hasText: 'Dark mode' })).toHaveCount(1)
  })

  test('D6 a move to In work opens Move to Triage; cancelling it changes nothing', async ({ page }) => {
    const state = await stub(page, FEW)
    await page.route(/\/api\/repos\/alpha\/ideas\/\d+\/triage.*$/, (route) => route.fulfill({ status: 500, json: { detail: 'not needed' } }))
    await page.setViewportSize({ width: 1280, height: 860 })
    await open(page)
    const ready = cards(page).filter({ hasText: 'Rate-limit the coupon' })
    await ready.focus()
    await page.keyboard.press('Alt+ArrowRight')
    const dialog = page.getByRole('dialog')
    await expect(dialog).toContainText('Move to Triage')
    await dialog.getByRole('button', { name: /Cancel|Close/ }).first().click()
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('[data-testid="idea-column"][data-group="ready"]').getByTestId('idea-card').filter({ hasText: 'Rate-limit' })).toHaveCount(1)
    expect(state.patches).toEqual([])
  })

  test('with reduced motion the notes are straight and still', async ({ page }) => {
    await stub(page, FEW)
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await open(page)
    const note = cards(page).first()
    await expect(note).toBeVisible()
    expect(await note.evaluate((el) => getComputedStyle(el).transform)).toBe('none')
    expect(await note.evaluate((el) => getComputedStyle(el).transitionDuration)).toMatch(/^0s(, 0s)*$/)
  })

  const toasts = (page: Page) => page.locator('[data-sonner-toast]')
  const shredButton = (page: Page, title: string) => page.getByRole('button', { name: new RegExp(`^Shred “${title}`) })

  test('shred with the button on desktop: strips, a line, Undo, and after the wait the idea is deleted for good', async ({ page }) => {
    const state = await stub(page, FEW)
    await page.setViewportSize({ width: 1280, height: 860 })
    await open(page)
    const dark = shredButton(page, 'Dark mode')
    await expect(dark).toHaveCSS('opacity', '0') // with a mouse it shows on hover
    await cards(page).filter({ hasText: 'Dark mode' }).hover()
    await expect(dark).toHaveCSS('opacity', '1')
    await dark.click()
    await expect(page).toHaveURL(new RegExp(`${rp('/ideas')}$`)) // the button does not open the idea
    await expect(cards(page)).toHaveCount(7)
    await expect(page.getByTestId('shred-strips')).toHaveCount(1)
    await expect(toasts(page).first()).toContainText(/Dark mode/)
    await expect(page.getByTestId('shred-strips')).toHaveCount(0) // the strips are gone after about a second
    await toasts(page).first().getByRole('button', { name: 'Undo' }).click()
    await expect(cards(page)).toHaveCount(8)
    expect(state.deletes).toEqual([])
    // not undone: really deleted after the wait
    await cards(page).filter({ hasText: 'Saved carts' }).hover()
    await shredButton(page, 'Saved carts').click()
    await expect(cards(page)).toHaveCount(7)
    await expect.poll(() => state.deletes, { timeout: 12_000 }).toEqual([1])
    await expect(cards(page)).toHaveCount(7)
    await page.reload()
    await expect(cards(page)).toHaveCount(7)
  })

  test('shred at 360: a 44 px button on every note, no sideways scroll, Undo brings it back', async ({ page }) => {
    const state = await stub(page, FEW)
    await page.setViewportSize({ width: 360, height: 780 })
    await open(page)
    const button = shredButton(page, 'Saved carts')
    await expect(button).toHaveCSS('opacity', '1') // no hover on a phone
    const box = (await button.boundingBox())!
    expect(box.width).toBeGreaterThanOrEqual(43.5)
    expect(box.height).toBeGreaterThanOrEqual(43.5)
    const card = (await cards(page).filter({ hasText: 'Saved carts' }).boundingBox())!
    expect(box.x).toBeGreaterThanOrEqual(card.x - 4)
    expect(box.x + box.width).toBeLessThanOrEqual(card.x + card.width + 4)
    expect(await noHorizontalScroll(page)).toBe(true)
    await button.click()
    await expect(cards(page)).toHaveCount(1)
    await expect(toasts(page).first()).toContainText(/Saved carts/)
    expect(await noHorizontalScroll(page)).toBe(true)
    await toasts(page).first().getByRole('button', { name: 'Undo' }).click()
    await expect(cards(page)).toHaveCount(2)
    expect(state.deletes).toEqual([])
  })

  test('drag a note to the shredder (desktop); a note with a ticket gets no shredder', async ({ page }) => {
    const state = await stub(page, FEW)
    await page.setViewportSize({ width: 1280, height: 860 })
    await open(page)
    const zone = page.getByTestId('shredder-zone')
    await expect(zone).toHaveCSS('opacity', '0') // only while a note is dragged
    const drag = async (title: string, to: () => Promise<{ x: number; y: number }>, drop: boolean) => {
      const from = (await cards(page).filter({ hasText: title }).boundingBox())!
      await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2)
      await page.mouse.down()
      await page.mouse.move(from.x + from.width / 2 + 40, from.y + from.height / 2 + 40, { steps: 4 })
      const at = await to()
      await page.mouse.move(at.x, at.y, { steps: 12 })
      if (!drop) return
      await page.mouse.up()
    }
    const center = async () => { const z = (await zone.boundingBox())!; return { x: z.x + z.width / 2, y: z.y + z.height / 2 } }
    // a note with a ticket: no shredder while it is dragged, and a drop there does nothing
    await drag('Address autocomplete', center, true)
    await expect(zone).toHaveCSS('opacity', '0')
    await expect(cards(page)).toHaveCount(8)
    await expect(toasts(page)).toHaveCount(0)
    // a free note: the zone lights up and the drop shreds it
    await drag('Dark mode', center, false)
    await expect(zone).toHaveCSS('opacity', '1')
    await expect(zone).toHaveAttribute('data-over', 'true')
    await page.mouse.up()
    await expect(cards(page)).toHaveCount(7)
    await expect(cards(page).filter({ hasText: 'Dark mode' })).toHaveCount(0)
    await expect(toasts(page).first()).toContainText(/Dark mode/)
    expect(state.patches).toEqual([]) // the drop shredded it; it did not move it
    await toasts(page).first().getByRole('button', { name: 'Undo' }).click()
    await expect(cards(page).filter({ hasText: 'Dark mode' })).toHaveCount(1)
  })

  test('with reduced motion a shred draws no strips: the line and the result are all there is', async ({ page }) => {
    await stub(page, FEW)
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await page.setViewportSize({ width: 1280, height: 860 })
    await open(page)
    await cards(page).filter({ hasText: 'Dark mode' }).hover()
    await shredButton(page, 'Dark mode').click()
    await expect(cards(page)).toHaveCount(7)
    await expect(toasts(page).first()).toContainText(/Dark mode/)
    await expect(page.getByTestId('shred-strips')).toHaveCount(0)
  })

  test('D11 Ask answers with links to ideas', async ({ page }) => {
    await stub(page, FEW)
    const asked: unknown[] = []
    await page.route(/\/api\/repos\/alpha\/ideas\/ai\/estimates$/, (route) => route.fulfill({
      json: { grill_quick: 0.4, grill_normal: 1.2, grill_deep: 2.8, review: 0.5, chat: 0.1, ask: 0.15, questions: { quick: 5, normal: 10, deep: 20 } },
    }))
    await page.route(/\/api\/repos\/alpha\/ideas\/ask$/, (route) => {
      asked.push(route.request().postDataJSON())
      return route.fulfill({
        json: {
          answer: 'Two ideas touch the cart:\n\n- **Saved carts** survive logging out\n- **One-tap reorder** starts from the history',
          ideas: [{ id: 1, title: FEW[0].title }, { id: 3, title: FEW[2].title }],
          cost_usd: 0.14,
        },
      })
    })
    await open(page)
    await page.getByLabel('Ask a question about your ideas').fill('Which ideas change the cart?')
    await page.getByRole('button', { name: /^Ask/ }).click()
    const answer = page.getByTestId('ask-answer')
    await expect(answer).toContainText('Two ideas touch the cart')
    await expect(answer).toContainText('This answer cost $0.14')
    expect(JSON.stringify(asked)).toContain('Which ideas change the cart?')
    const links = page.getByRole('list', { name: 'Ideas in the answer' }).getByRole('link')
    await expect(links).toHaveCount(2)
    await expect(links.nth(1)).toHaveAttribute('href', new RegExp(`${rp('/ideas/3')}$`))
    await shoot(page, 'D11', 'ideas-page', 'ask-answer', async () => {
      await expect(links.first()).toBeVisible()
      await noHorizontalScroll(page)
    })
    await links.nth(1).click()
    await expect(page).toHaveURL(new RegExp(`${rp('/ideas/3')}$`))
  })
})
