// The Ideas page and the quick capture (#1143, design 976): capture from the page box and the header, instant search,
// filters and grouping, 200 ideas, the phone tabs, and the logo that opens the page.
// The list API answers from an in-memory stub (the server side is covered by server/tests/test_idea_api.py); one test
// goes through the real API. Screenshots (360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { api, noHorizontalScroll, rp, wp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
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

/** An in-memory ideas API for the repo `alpha`. `failCreate`: the next saves answer 500. */
async function stub(page: Page, initial: StubIdea[]) {
  const state = { ideas: [...initial], failCreate: false, created: [] as unknown[], lists: 0, patches: [] as unknown[] }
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
    if (req.method() === 'PATCH') {
      const body = req.postDataJSON() as { tags?: string[] }
      state.patches.push(body)
      const hit = state.ideas.find((i) => i.id === id)
      if (hit && body.tags) hit.tags = body.tags
      return route.fulfill({ json: hit })
    }
    return route.fulfill({ status: 405, json: { detail: 'not stubbed' } })
  })
  return state
}

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

async function shoot(page: Page, requirement: string, screen: string, state: string, ready: () => Promise<void>) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await ready()
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file) })
      record({ requirement, screen, state, viewport: v.name, theme, file })
    }
  }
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

  test('R1 empty: a prompt that points to the capture box', async ({ page }) => {
    await stub(page, [])
    await open(page)
    await expect(page.getByTestId('ideas-empty')).toContainText('first idea goes in the box above')
    await shoot(page, 'R1', 'ideas-page', 'empty', async () => { await expect(page.getByTestId('ideas-empty')).toBeVisible() })
  })

  test('R2 a few ideas, R62 title, R63 maturity, status and tags, R64 source, R66 ticket of an In work idea', async ({ page }) => {
    await stub(page, FEW)
    await open(page)
    await expect(cards(page)).toHaveCount(7) // Closed is hidden until asked for
    const columns = page.getByTestId('idea-column')
    await expect(columns).toHaveText([/Spark/, /Shaping/, /Ready/, /In work/])
    const dark = cards(page).filter({ hasText: 'Dark mode for the order confirmation emails?' })
    await expect(dark).toContainText('#ui')
    await expect(dark.getByTestId('idea-source')).toHaveText('Quick add')
    await expect(dark.getByTestId('idea-status')).toHaveText('Active')
    const work = cards(page).filter({ hasText: 'Address autocomplete at checkout' })
    await expect(work).toContainText('#123')
    await expect(cards(page).filter({ hasText: 'Move image resizing' }).getByTestId('idea-status')).toHaveText('Needs you')
    await expect(cards(page).filter({ hasText: 'Move image resizing' })).toContainText('Ready?')
    await expect(cards(page).filter({ hasText: 'One-tap reorder' }).getByTestId('idea-source')).toHaveText('Telegram')
    const ready = async () => { await expect(cards(page).first()).toBeVisible() }
    await shoot(page, 'R2', 'ideas-page', 'a-few-ideas', ready)
    await shoot(page, 'R62', 'ideas-page', 'idea-title', ready)
    await shoot(page, 'R63', 'ideas-page', 'maturity-status-tags', ready)
    await shoot(page, 'R64', 'ideas-page', 'source', ready)
    await shoot(page, 'R66', 'ideas-page', 'in-work-ticket', ready)
  })

  test('R3 200 ideas: all rendered, search filters at once, no horizontal scroll', async ({ page }) => {
    const many = Array.from({ length: 200 }, (_, i) => idea(i + 1, `Idea number ${i + 1} about ${i % 2 ? 'checkout' : 'search'}`, {
      maturity: ['spark', 'shaping', 'ready', 'in_work'][i % 4], tags: [STARTER[i % STARTER.length]],
    }))
    const state = await stub(page, many)
    await open(page)
    await expect(cards(page)).toHaveCount(200)
    await search(page).fill('checkout')
    await expect(cards(page)).toHaveCount(100)
    await search(page).fill('')
    await expect(cards(page)).toHaveCount(200)
    expect(state.lists).toBe(1) // search never asks the server again
    expect(await noHorizontalScroll(page)).toBe(true)
    await shoot(page, 'R3', 'ideas-page', '200-ideas', async () => { await expect(cards(page).first()).toBeVisible() })
  })

  test('R4 filtered and grouped by maturity, status and tag', async ({ page }) => {
    await stub(page, FEW)
    await open(page)
    await page.getByTestId('filters-button').click()
    await page.getByTestId('ideas-filters').getByRole('button', { name: /#ui/ }).click()
    await expect(cards(page)).toHaveCount(3)
    await expect(page.getByTestId('filters-button')).toContainText('· 1')
    await page.getByLabel('Group by').selectOption('status')
    await expect(page.getByTestId('idea-column')).toHaveCount(3)
    await page.getByLabel('Group by').selectOption('tag')
    await expect(page.getByTestId('idea-column').first()).toBeVisible()
    await page.getByLabel('Group by').selectOption('maturity')
    await shoot(page, 'R4', 'ideas-page', 'filtered-or-grouped', async () => { await expect(cards(page).first()).toBeVisible() })
  })

  test('R5 search results; at 360 the first group with a match is the open tab', async ({ page }) => {
    await stub(page, FEW)
    await open(page)
    await search(page).fill('image resizing')
    await expect(cards(page)).toHaveCount(1)
    await shoot(page, 'R5', 'ideas-page', 'search-results', async () => {
      await expect(cards(page)).toHaveCount(1)
      if ((page.viewportSize()?.width ?? 1000) < 768) {
        await expect(page.getByTestId('tab-shaping')).toHaveAttribute('aria-selected', 'true')
        await expect(page.getByTestId('tab-spark')).toHaveAttribute('aria-selected', 'false')
      }
    })
  })

  test('R6 no matches says so and offers to clear', async ({ page }) => {
    await stub(page, FEW)
    await open(page)
    await search(page).fill('zzzz nothing')
    await expect(page.getByTestId('ideas-no-matches')).toBeVisible()
    await shoot(page, 'R6', 'ideas-page', 'no-matches', async () => { await expect(page.getByTestId('ideas-no-matches')).toBeVisible() })
    await page.getByRole('button', { name: /clear search/i }).click()
    await expect(cards(page)).toHaveCount(7)
  })

  test('R9 phone: tabs with counts, Filters with its own icon and a tags hint, touch targets of 44 px', async ({ page }) => {
    await stub(page, FEW)
    await page.setViewportSize({ width: 360, height: 780 })
    await open(page)
    await expect(page.getByTestId('tab-spark')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('tab-spark')).toContainText('2')
    const button = page.getByTestId('filters-button')
    await expect(button).toContainText('tags')
    await expect(button.locator('svg.lucide-search')).toHaveCount(0)
    for (const el of [button, page.getByTestId('tab-shaping'), search(page)]) expect((await el.boundingBox())!.height).toBeGreaterThanOrEqual(44)
    expect(await noHorizontalScroll(page)).toBe(true)
    // the header quick add must not squeeze the repo switcher (it was 22 px wide at 360)
    expect((await page.getByTestId('repo-switcher').boundingBox())!.width).toBeGreaterThanOrEqual(44)
    await shoot(page, 'R9', 'ideas-page', 'phone', async () => { await expect(cards(page).first()).toBeVisible() })
  })

  test('R10 the page box saves with Enter, R12 shows the suggested tags and they toggle', async ({ page }) => {
    const state = await stub(page, FEW)
    await open(page)
    const box = page.getByLabel('New idea')
    await shoot(page, 'R10', 'quick-capture', 'page-box', async () => { await expect(box).toBeVisible() })
    await box.fill('Fix the broken button on the phone screen')
    await box.press('Enter')
    const saved = page.getByTestId('idea-saved')
    await expect(saved).toContainText('#ui')
    await expect(box).toHaveValue('')
    await expect(cards(page).filter({ hasText: 'Fix the broken button' })).toHaveCount(1)
    expect(state.created).toEqual([{ text: 'Fix the broken button on the phone screen', source_kind: 'page' }])
    await saved.getByRole('button', { name: '#bug' }).click()
    await expect.poll(() => state.patches).toEqual([{ tags: ['ui'] }])
    await shoot(page, 'R12', 'quick-capture', 'saved-with-suggested-tags', async () => { await expect(saved).toBeVisible() })
  })

  test('R13 a failed save shows the error under the box and keeps the text', async ({ page }) => {
    const state = await stub(page, FEW)
    state.failCreate = true
    await open(page)
    const box = page.getByLabel('New idea')
    await box.fill('My careful idea')
    await box.press('Enter')
    await expect(page.getByRole('alert')).toContainText('The server could not save it')
    await expect(box).toHaveValue('My careful idea')
    await shoot(page, 'R13', 'quick-capture', 'error', async () => { await expect(page.getByRole('alert')).toBeVisible() })
  })

  test('R11 the header quick add works from another page (a bottom sheet at 360), and keeps the text on an error', async ({ page }) => {
    const state = await stub(page, FEW)
    await page.goto(wp())
    await page.getByTestId('quick-add-idea').click()
    const field = page.getByLabel('New idea')
    await expect(field).toBeVisible()
    await field.fill('Quick one from the board')
    await shoot(page, 'R11', 'quick-capture', 'header-quick-add-from-another-page', async () => {
      await expect(field).toBeVisible()
      if ((page.viewportSize()?.width ?? 1000) < 768) {
        const save = page.getByRole('button', { name: 'Save', exact: true })
        await expect.poll(async () => (await save.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44)
        await expect.poll(async () => { const box = await page.getByRole('dialog').boundingBox(); return box ? box.y + box.height : 0 }).toBeGreaterThan(700) // bottom aligned
      }
    })
    state.failCreate = true
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('The server could not save it')
    await expect(field).toHaveValue('Quick one from the board')
    state.failCreate = false
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(field).toHaveCount(0)
    await expect(page.getByTestId('idea-saved')).toBeVisible()
    expect(state.created.at(-1)).toEqual({ text: 'Quick one from the board', source_kind: 'header' })
  })

  test('R72 R73 R78 R79 through the real API: stored per repo, first note kept as written, tags suggested, searchable', async ({ page, request }) => {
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

  test('R69 Ask answers with links to ideas', async ({ page }) => {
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
    await shoot(page, 'R69', 'ideas-page', 'ask-answer-links', async () => {
      await expect(links.first()).toBeVisible()
      await noHorizontalScroll(page)
    })
    await links.nth(1).click()
    await expect(page).toHaveURL(new RegExp(`${rp('/ideas/3')}$`))
  })
})
