// Onboarding (no active factory), the paused / sync-error banners, the runtime popover and server error messages.
// The e2e server is shared by every spec, so these states are arranged with `page.route` mocks on top of the real
// responses instead of changing the real runtime (pausing it or clearing the active factory would break other specs).
import { test, expect, type Page } from '@playwright/test'

interface RuntimeJson { state: string; sync_error: string | null; needs_setup: string[]; active_factory: string | null; [k: string]: unknown }
interface BoardJson { runtime: RuntimeJson; active_factory: string | null; columns: { id: string; kind: string }[]; [k: string]: unknown }

async function mockRuntime(page: Page, patch: (r: RuntimeJson) => void, board?: (b: BoardJson) => void) {
  await page.route('**/api/runtime', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    try {
      const res = await route.fetch()
      const r = (await res.json()) as RuntimeJson
      patch(r)
      await route.fulfill({ response: res, json: r })
    } catch { /* page closed */ }
  })
  await page.route('**/api/board', async (route) => {
    try {
      const res = await route.fetch()
      const b = (await res.json()) as BoardJson
      patch(b.runtime)
      board?.(b)
      await route.fulfill({ response: res, json: b })
    } catch { /* page closed */ }
  })
}

const noFactory = (r: RuntimeJson) => {
  r.active_factory = null
  r.needs_setup = ['no_active_factory']
  r.state = 'running'
  r.sync_error = null
}
const onlyBaseColumns = (b: BoardJson) => {
  b.active_factory = null
  b.columns = b.columns.filter((c) => ['backlog', 'ready', 'done', 'failed'].includes(c.kind))
}

function exploreRun(status: string) {
  const now = new Date().toISOString()
  return {
    ticket: 'explore', seq: 1, kind: 'explore', status, factory_name: null, issue: null, created_at: now,
    started_at: now, finished_at: null, duration_ms: null, cost_usd: 0, error: null, pr: null, current: ['Explore'],
  }
}

// Route handlers may still be awaiting `route.fetch()` (SSE-driven refetches) when a test ends; without this the
// context teardown fails with "Target page, context or browser has been closed".
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test.describe('onboarding', () => {
  test('no active factory shows the setup screen; Explore starts the explorer and shows progress', async ({ page }) => {
    await mockRuntime(page, noFactory, onlyBaseColumns)
    let started = false
    await page.route('**/api/runs?ticket=explore', (route) => route.fulfill({ json: started ? [exploreRun('running')] : [] }))
    await page.route('**/api/explore', (route) => {
      started = true
      return route.fulfill({ json: exploreRun('queued') })
    })

    await page.goto('/')
    const screen = page.getByTestId('onboarding')
    await expect(screen).toBeVisible()
    await expect(screen.getByRole('heading', { name: 'Set up your factory' })).toBeVisible()
    await expect(page.getByTestId('use-default')).toBeVisible()
    await expect(page.getByTestId('runtime-pill')).toContainText(/setup/i)

    await page.getByTestId('explore-button').click()
    await expect(page.getByTestId('explore-running')).toBeVisible()
  })

  test('a finished exploration links to the drafted factory', async ({ page }) => {
    await mockRuntime(page, noFactory, onlyBaseColumns)
    const done = { ...exploreRun('succeeded'), finished_at: new Date().toISOString(), current: [] }
    await page.route('**/api/runs?ticket=explore', (route) => route.fulfill({ json: [done] }))
    await page.route('**/api/runs/explore/1', (route) =>
      route.fulfill({ json: { record: { ...done, explore: { factory_name: 'widgets', files: ['.mifal/factories/widgets/factory.yaml'] } } } }),
    )
    await page.goto('/')
    await expect(page.getByTestId('explore-done')).toBeVisible()
    await expect(page.getByTestId('review-draft')).toBeEnabled()
  })

  test('“Use the default template” reports activation errors inline', async ({ page }) => {
    await mockRuntime(page, noFactory, onlyBaseColumns)
    await page.route('**/api/runtime/active-factory', (route) =>
      route.fulfill({
        status: 422,
        json: {
          detail: "Factory 'default' has 1 error: Agent node 'Coder' has no agent",
          issues: [{ severity: 'error', code: 'agent-missing', message: "Agent node 'Coder' has no agent", node_id: 'n_code', edge_id: null }],
        },
      }),
    )
    await page.goto('/')
    await page.getByTestId('use-default').click()
    const error = page.getByTestId('activation-error')
    await expect(error).toBeVisible()
    await expect(error).toContainText("Agent node 'Coder' has no agent")
  })
})

test.describe('board banners', () => {
  test('paused runtime: banner with Resume, popover explains the state', async ({ page }) => {
    await mockRuntime(page, (r) => { r.state = 'paused'; r.sync_error = null })
    let resumed = false
    await page.route('**/api/runtime/resume', async (route) => {
      resumed = true
      await route.fulfill({ json: { state: 'running', external_owner: null, active_factory: 'default', repo: 'acme/widgets', running: 0, queued: 0, max_concurrent: 3, last_sync_at: null, sync_error: null, poll_interval_override_s: 1, needs_setup: [] } })
    })
    await page.goto('/')
    const banners = page.getByTestId('board-banners')
    await expect(banners).toContainText('Runtime paused')
    await page.getByTestId('runtime-pill').click()
    await expect(page.getByTestId('runtime-summary')).toContainText('Paused')
    await page.keyboard.press('Escape')
    await page.getByTestId('banner-resume').click()
    await expect.poll(() => resumed).toBe(true)
  })

  test('sync error banner shows the GitHub message and links to settings', async ({ page }) => {
    await mockRuntime(page, (r) => { r.state = 'running'; r.sync_error = 'GitHub returned HTTP 401 for GET repos/acme/widgets: Bad credentials' })
    await page.goto('/')
    const banners = page.getByTestId('board-banners')
    await expect(banners).toContainText('GitHub sync failed')
    await expect(banners).toContainText('Bad credentials')
    await banners.getByRole('link', { name: /settings/i }).click()
    await expect(page).toHaveURL(/\/settings$/)
  })

  test('a refused move shows the server’s explanation', async ({ page, isMobile }) => {
    test.skip(isMobile, 'card menus are covered on desktop')
    const detail = 'No GitHub repository is configured. Set it in Settings → Repository, or add a GitHub `origin` remote to this project, then try again.'
    await page.route('**/api/issues/*/move', (route) => route.fulfill({ status: 409, json: { detail } }))
    await page.goto('/')
    const backlog = page.getByTestId('column-backlog')
    const first = backlog.locator('[data-testid^="card-"]').first()
    await first.hover()
    await first.locator('[data-testid^="card-menu-"]').click()
    await page.getByTestId('action-send_ready').click()
    await expect(page.getByText('No GitHub repository is configured', { exact: false })).toBeVisible()
  })
})

test('settings show when the poll interval is overridden by the environment', async ({ page }) => {
  await page.goto('/settings')
  // the e2e server runs with MIFAL_POLL_INTERVAL_S=1, yet the saved value (≥ 5) is what the form shows and saves
  await expect(page.getByTestId('poll-override-note')).toContainText('every 1s')
  const value = Number(await page.getByTestId('settings-poll-interval').inputValue())
  expect(value).toBeGreaterThanOrEqual(5)
})
