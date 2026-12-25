import { test, expect, type APIRequestContext, type Page, type Route } from '@playwright/test'
import { card, claimToBacklog, dragTo, noHorizontalScroll, api, rp, wp, setActive } from './helpers'

// Issue ownership (see global-setup.ts): the desktop project uses #1-#3, the mobile project #4-#6.
// Tests that need a precise board layout (reorder, cancel dialog, pause) rewrite the /api/board response
// instead of racing the real runtime, so they never disturb other specs.

interface BoardJson {
  columns: { id: string; kind: string; title: string; count: number }[]
  cards: { number: number; column: string; queue_pos: number | null; run: unknown; labels: string[]; title: string }[]
  runtime: { state: string }
  [k: string]: unknown
}

async function mockBoard(page: Page, mutate: (b: BoardJson) => void) {
  await page.route('**/api/repos/alpha/workflows/default/board', async (route) => {
    try {
      const res = await route.fetch()
      const b = (await res.json()) as BoardJson
      mutate(b)
      await route.fulfill({ response: res, json: b })
    } catch {
      /* the test finished while a refetch was in flight */
    }
  })
}

function runningRun(ticket: string, current: string) {
  return {
    ticket, seq: 1, kind: 'issue', status: 'running', current: [current], started_at: new Date().toISOString(), duration_ms: null,
    cost_usd: 0.02, attempt_label: null, branches: [], error: null, pr: null,
  }
}

// Route handlers may still be awaiting `route.fetch()` (SSE-driven refetches) when a test ends; without this the
// context teardown fails with "Target page, context or browser has been closed".
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test.beforeAll(async ({ request }) => {
  await setActive(request, 'default', 1)
})

// A board's Backlog lists only claimed tickets (#522). Each test claims just the tickets it needs, never in a hook:
// a claim cancels a run, and a hook runs again in every worker (and on a retry), which would cancel the runs of other tests.
// A ticket already in Backlog is left alone: a needless move would refetch the boards other tests have open mid-drag.
// The board is settled once the live feed is connected: its first refetch would re-render the cards under a drag.
async function settled(page: Page) {
  await expect(page.getByTestId('live-indicator')).toHaveAttribute('data-connected', 'true')
}

async function claim(request: APIRequestContext, ...numbers: number[]) {
  const res = await request.get(`${api()}/workflows/default/board`)
  expect(res.status()).toBe(200)
  const board = (await res.json()) as BoardJson
  for (const n of numbers) {
    if (board.cards.find((c) => c.number === n)?.column !== 'backlog') await claimToBacklog(request, n)
  }
}

test.describe('board (desktop)', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop only')

  test('columns render from the default workflow, with the shell nav and runtime pill', async ({ page, request }) => {
    await claim(request, 2)
    await page.goto(wp())
    await expect(page.getByTestId('column-backlog')).toBeVisible()
    await expect(page.getByTestId('column-ready')).toBeVisible()
    await expect(page.getByTestId('column-done')).toBeAttached()
    await expect(page.getByTestId('column-failed')).toBeAttached()
    // node columns come from the workflow: at least one agent column and the review group
    expect(await page.locator('[data-testid^="column-node:"]').count()).toBeGreaterThan(1)
    await expect(page.locator('[data-testid^="column-group:"]')).toHaveCount(1)
    await expect(page.getByTestId('board-repo')).toHaveText('acme/widgets')
    await expect(page.getByTestId('active-workflow-chip')).toContainText('Development')
    await expect(page.getByTestId('workflow-tabs')).toBeVisible()
    await expect(page.getByTestId('workflow-tab-default')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('nav-board')).toHaveAttribute('aria-current', 'page')
    await expect(page.getByTestId('runtime-pill')).toBeVisible()
    await expect(page.getByTestId('live-indicator')).toHaveAttribute('data-connected', 'true')
    await expect(card(page, 2)).toBeVisible()
  })

  test('drag #1 from Backlog to Ready; the runtime carries it through to Done with a PR link', async ({ page, request }) => {
    await claim(request, 1)
    test.setTimeout(150_000)
    await page.goto(wp())
    await settled(page)
    const c = card(page, 1)
    await expect(c).toHaveAttribute('data-column', 'backlog')
    await dragTo(page, c, page.getByTestId('column-ready'))
    // optimistic move first, then the runtime takes it into the flow
    await expect(c).not.toHaveAttribute('data-column', 'backlog')
    await expect.poll(async () => c.getAttribute('data-column'), { timeout: 120_000, intervals: [500, 1000] }).toBe('done')
    const pr = page.getByTestId('pr-link-1')
    await expect(pr).toBeVisible()
    await expect(pr).toHaveAttribute('href', /pull\/\d+|github\.com/)
    await expect(pr).toHaveAttribute('target', '_blank')
  })

  test('reorder inside Ready sends `before`', async ({ page, request }) => {
    await claim(request, 2, 3)
    await mockBoard(page, (b) => {
      for (const n of [2, 3]) {
        const c = b.cards.find((x) => x.number === n)!
        c.column = 'ready'
        c.run = null
        c.queue_pos = n - 2
      }
    })
    const moves: unknown[] = []
    await page.route('**/api/repos/alpha/issues/*/move', async (route: Route) => {
      moves.push(route.request().postDataJSON())
      await route.fulfill({ json: {} }) // not a Board: the UI keeps its optimistic state
    })
    await page.goto(wp())
    await settled(page)
    const ready = page.getByTestId('column-ready')
    await expect(ready.getByTestId('card-2')).toBeVisible()
    await expect(ready.getByTestId('card-3')).toBeVisible()
    // drag #3 onto the top half of #2
    await dragTo(page, card(page, 3), card(page, 2), { toYOffset: 8 })
    await expect.poll(() => moves.length).toBe(1)
    // the request also names the state the card was seen in, so the server can refuse a move made on a stale board
    expect(moves[0]).toEqual({ to: 'ready', workflow: 'default', before: 2, expect: { column: 'ready', run_seq: null } })
  })

  test('Cancel run of an in-flow card asks first, and dragging it to Backlog does nothing', async ({ page, request }) => {
    await claim(request, 2)
    let nodeCol = ''
    await mockBoard(page, (b) => {
      nodeCol = b.columns.find((c) => c.kind === 'node')!.id
      const c = b.cards.find((x) => x.number === 2)!
      c.column = nodeCol
      c.run = runningRun('2', 'Planner')
    })
    const calls: string[] = []
    await page.route('**/api/repos/alpha/issues/2/cancel', async (route) => {
      calls.push('cancel')
      await route.fulfill({ json: {} })
    })
    await page.goto(wp())
    const c = card(page, 2)
    await expect(c).toHaveAttribute('data-column', /node:/)
    // menu → Cancel run → dialog → keep running (nothing sent)
    await page.getByTestId('card-menu-2').click()
    await page.getByTestId('action-cancel_run').click()
    const dialog = page.getByTestId('cancel-dialog')
    await expect(dialog).toContainText('Cancel the run for #2?')
    await dialog.getByRole('button', { name: 'Keep running' }).click()
    await expect(dialog).toBeHidden()
    expect(calls).toHaveLength(0)
    // confirm this time
    await page.getByTestId('card-menu-2').click()
    await page.getByTestId('action-cancel_run').click()
    await page.getByTestId('cancel-confirm').click()
    await expect.poll(() => calls.length).toBe(1)
    await expect(page.getByTestId('cancel-dialog')).toBeHidden()

    // a started run would stay the card's latest run (Failed), so there is no drag to Backlog for it
    await dragTo(page, c, page.getByTestId('column-backlog'))
    await page.waitForTimeout(300)
    await expect(page.getByTestId('cancel-dialog')).toBeHidden()
    await expect(c).toHaveAttribute('data-column', /node:/)
  })

  test('a drag from a stale board is refused by the server and the card does not move', async ({ page, request }) => {
    await claim(request, 3)
    // the board shows #3 in Backlog, but the server knows better: the move carries the column the page believed
    await page.route('**/api/repos/alpha/issues/3/move', async (route) => {
      const body = route.request().postDataJSON()
      await route.continue({ postData: JSON.stringify({ ...body, expect: { column: 'node:gone', run_seq: 7 } }) })
    })
    await page.goto(wp())
    await settled(page)
    const c = card(page, 3)
    await expect(c).toHaveAttribute('data-column', 'backlog')
    await dragTo(page, c, page.getByTestId('column-ready'))
    await expect(page.getByText(/Nothing was moved/)).toBeVisible()
    await expect(c).toHaveAttribute('data-column', 'backlog')
    const board = await (await page.request.get(`${api()}/workflows/default/board`)).json()
    expect(board.cards.find((x: { number: number }) => x.number === 3).column).toBe('backlog')
  })

  test('runtime pill popover: Pause then Resume', async ({ page }) => {
    let state = 'running'
    await page.route('**/api/repos/alpha/runtime', async (route) => {
      const res = await route.fetch()
      await route.fulfill({ response: res, json: { ...(await res.json()), state } })
    })
    await page.route('**/api/repos/alpha/runtime/pause', async (route) => {
      state = 'paused'
      const res = await page.request.get(`${api()}/runtime`)
      await route.fulfill({ json: { ...(await res.json()), state } })
    })
    await page.route('**/api/repos/alpha/runtime/resume', async (route) => {
      state = 'running'
      const res = await page.request.get(`${api()}/runtime`)
      await route.fulfill({ json: { ...(await res.json()), state } })
    })
    await page.goto(wp())
    const pill = page.getByTestId('runtime-pill')
    await expect(pill).toHaveAttribute('data-state-kind', /running|idle/)
    await pill.click()
    await expect(page.getByTestId('runtime-popover')).toContainText(/default|Development/)
    await page.getByTestId('runtime-toggle').click()
    await expect(pill).toHaveAttribute('data-state-kind', 'paused')
    await expect(page.getByTestId('runtime-toggle')).toContainText('Resume')
    await page.getByTestId('runtime-toggle').click()
    await expect(pill).toHaveAttribute('data-state-kind', /running|idle/)
  })

  test('clicking a backlog card opens the issue preview; the URL is deep-linkable', async ({ page, request }) => {
    await claim(request, 3)
    await page.goto(wp())
    await page.getByRole('button', { name: /^Open #3:/ }).click()
    await expect(page).toHaveURL(/\?issue=3$/)
    await expect(page.getByTestId('issue-sheet-title')).toContainText('Paginate the issues table')
    await page.goBack()
    await expect(page.getByTestId('issue-sheet')).toBeHidden()
    await page.goto(wp() + '?issue=3')
    await expect(page.getByTestId('issue-sheet-title')).toContainText('Paginate')
  })

  test('Backlog search narrows the cards', async ({ page, request }) => {
    await claim(request, 3)
    await page.goto(wp())
    await page.getByTestId('backlog-search-toggle').click()
    await page.getByTestId('backlog-search').fill('paginate')
    await expect(page.getByTestId('column-backlog').locator("[data-column]")).toHaveCount(1)
    await expect(card(page, 3)).toBeVisible()
  })

  test('command palette: navigation and runtime commands', async ({ page }) => {
    const run = async (q: string) => {
      await page.keyboard.press('ControlOrMeta+k')
      const input = page.getByTestId('command-input')
      await expect(input).toBeVisible()
      await input.fill(q)
      await page.keyboard.press('Enter')
      await expect(input).toHaveCount(0)
    }
    await page.goto(wp())
    await expect(page.getByTestId('column-backlog')).toBeVisible()
    await run('Go to Repo settings')
    await expect(page).toHaveURL(/\/r\/alpha\/settings$/)
    await run('Go to Board')
    await expect(page).toHaveURL(/\/r\/alpha\/w\/default$/)
    await expect(page.getByTestId('column-backlog')).toBeVisible()
    await run('Open issue #3')
    await expect(page).toHaveURL(/\?issue=3$/)
  })
})

test.describe('board (mobile)', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile only')

  test('tab bar, column chips and switching', async ({ page, request }) => {
    await claim(request, 4)
    await page.goto(wp())
    const bar = page.getByTestId('mobile-tab-bar')
    await expect(bar).toBeVisible()
    expect((await bar.boundingBox())!.height).toBeGreaterThanOrEqual(44)
    await expect(page.getByTestId('tab-board')).toHaveAttribute('aria-current', 'page')
    await expect(page.getByTestId('chip-backlog')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('chip-ready')).toHaveAttribute('aria-selected', 'false')
    await page.getByTestId('chip-ready').tap()
    await expect(page.getByTestId('chip-ready')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('chip-backlog')).toHaveAttribute('aria-selected', 'false')
    await expect(page.getByTestId('column-ready')).toBeVisible()
    await page.getByTestId('chip-backlog').tap()
    await expect(card(page, 4)).toBeVisible()
    // content is not hidden behind the bar and nothing scrolls sideways
    const last = (await page.getByTestId('column-backlog').boundingBox())!
    expect(last.y + last.height).toBeLessThanOrEqual((await bar.boundingBox())!.y + 1)
    expect(await noHorizontalScroll(page)).toBe(true)
    await page.getByTestId('tab-more').tap()
    await page.getByTestId('sheet-workflows').tap()
    await expect(page).toHaveURL(/\/workflows$/)
    await expect(page.getByTestId('mobile-tab-bar')).toBeVisible()
  })

  test('card menu "Send to Ready" works', async ({ page, request }) => {
    await claim(request, 5)
    await page.goto(wp())
    const c = card(page, 5)
    await expect(c).toHaveAttribute('data-column', 'backlog')
    const menu = page.getByTestId('card-menu-5')
    expect((await menu.boundingBox())!.height).toBeGreaterThanOrEqual(44)
    await menu.tap()
    await page.getByTestId('action-send_ready').tap()
    await expect.poll(async () => c.getAttribute('data-column'), { timeout: 20_000 }).not.toBe('backlog')
  })

  test('runtime state is reachable from the More sheet and touch sized', async ({ page }) => {
    // the header hides the pill on a phone (#1143): the More sheet has a Runtime row with the same details
    await page.goto(wp())
    await page.getByTestId('tab-more').tap()
    const row = page.getByTestId('sheet-runtime')
    await expect(row).toBeVisible()
    expect((await row.boundingBox())!.height).toBeGreaterThanOrEqual(44)
    await row.tap()
    await expect(page.getByTestId('runtime-popover')).toBeVisible()
    // Pause is only looked at: the runtime is shared by every spec
    const toggle = page.getByTestId('runtime-toggle')
    await expect(toggle).toBeVisible()
    expect((await toggle.boundingBox())!.height).toBeGreaterThanOrEqual(44)
  })
})
