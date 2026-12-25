// Onboarding (no active workflow), the paused / sync-error banners, the runtime popover and server error messages.
// The e2e server is shared by every spec, so these states are arranged with `page.route` mocks on top of the real
// responses instead of changing the real runtime (pausing it or deactivating the workflow would break other specs).
import { test, expect, type Page } from '@playwright/test'
import { ensureInBacklog, wp } from './helpers'

interface RuntimeJson { state: string; sync_error: string | null; needs_setup: string[]; active_workflows: string[]; [k: string]: unknown }
interface BoardJson { runtime: RuntimeJson; columns: { id: string; kind: string }[]; [k: string]: unknown }

async function mockRuntime(page: Page, patch: (r: RuntimeJson) => void, board?: (b: BoardJson) => void) {
  await page.route('**/api/repos/alpha/runtime', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    try {
      const res = await route.fetch()
      const r = (await res.json()) as RuntimeJson
      patch(r)
      await route.fulfill({ response: res, json: r })
    } catch { /* page closed */ }
  })
  await page.route('**/api/repos/alpha/workflows/default/board', async (route) => {
    try {
      const res = await route.fetch()
      const b = (await res.json()) as BoardJson
      patch(b.runtime)
      board?.(b)
      await route.fulfill({ response: res, json: b })
    } catch { /* page closed */ }
  })
}

const noWorkflow = (r: RuntimeJson) => {
  r.active_workflows = []
  r.needs_setup = ['no_active_workflow']
  r.state = 'running'
  r.sync_error = null
}
const onlyBaseColumns = (b: BoardJson) => {
  b.columns = b.columns.filter((c) => ['backlog', 'ready', 'done', 'failed'].includes(c.kind))
}

function exploreRun(status: string) {
  const now = new Date().toISOString()
  return {
    ticket: 'explore', seq: 1, kind: 'explore', status, workflow_id: null, issue: null, created_at: now,
    started_at: now, finished_at: null, duration_ms: null, cost_usd: 0, error: null, pr: null, current: ['Explore'],
  }
}

// Route handlers may still be awaiting `route.fetch()` (SSE-driven refetches) when a test ends; without this the
// context teardown fails with "Target page, context or browser has been closed".
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test.describe('onboarding', () => {
  test('no active workflow shows the setup screen; Explore starts the explorer and shows progress', async ({ page }) => {
    await mockRuntime(page, noWorkflow, onlyBaseColumns)
    let started = false
    await page.route('**/api/repos/alpha/runs?ticket=explore', (route) => route.fulfill({ json: started ? [exploreRun('running')] : [] }))
    await page.route('**/api/repos/alpha/explore', (route) => {
      started = true
      return route.fulfill({ json: exploreRun('queued') })
    })

    await page.goto(wp())
    const screen = page.getByTestId('onboarding')
    await expect(screen).toBeVisible()
    await expect(screen.getByRole('heading', { name: 'Set up a workflow' })).toBeVisible()
    await expect(page.getByTestId('use-default')).toBeVisible()
    await expect(page.getByTestId('runtime-pill')).toContainText(/setup/i)

    await page.getByTestId('explore-button').click()
    await expect(page.getByTestId('explore-running')).toBeVisible()
  })

  test('a finished exploration links to the drafted workflow', async ({ page }) => {
    await mockRuntime(page, noWorkflow, onlyBaseColumns)
    const done = { ...exploreRun('succeeded'), finished_at: new Date().toISOString(), current: [] }
    await page.route('**/api/repos/alpha/runs?ticket=explore', (route) => route.fulfill({ json: [done] }))
    await page.route('**/api/repos/alpha/runs/explore/1', (route) =>
      route.fulfill({ json: { record: { ...done, explore: { workflow_id: 'widgets', files: ['.mifal/workflows/widgets/versions/v1.yaml'] } } } }),
    )
    await page.goto(wp())
    await expect(page.getByTestId('explore-done')).toBeVisible()
    await expect(page.getByTestId('review-draft')).toBeEnabled()
  })

  test('“Use the Development template” reports activation errors inline', async ({ page }) => {
    await mockRuntime(page, noWorkflow, onlyBaseColumns)
    await page.route('**/api/repos/alpha/workflows', (route) =>
      route.request().method() === 'POST' ? route.fulfill({ status: 201, json: { meta: { id: 'development' }, latest_version: 1 } }) : route.fallback(),
    )
    await page.route('**/api/repos/alpha/workflows/development/active', (route) =>
      route.fulfill({
        status: 422,
        json: {
          detail: "Workflow 'development' has 1 error: Agent node 'Coder' has no agent",
          issues: [{ severity: 'error', code: 'agent-missing', message: "Agent node 'Coder' has no agent", node_id: 'n_code', edge_id: null }],
        },
      }),
    )
    await page.goto(wp())
    await page.getByTestId('use-default').click()
    const error = page.getByTestId('activation-error')
    await expect(error).toBeVisible()
    await expect(error).toContainText("Agent node 'Coder' has no agent")
  })
})

test.describe('board banners', () => {
  test('paused runtime: banner with Resume, popover explains the state', async ({ page, isMobile }) => {
    await mockRuntime(page, (r) => { r.state = 'paused'; r.sync_error = null })
    let resumed = false
    await page.route('**/api/repos/alpha/runtime/resume', async (route) => {
      resumed = true
      await route.fulfill({ json: { state: 'running', external_owner: null, active_workflows: ['default'], repo: 'acme/widgets', running: 0, queued: 0, max_concurrent: 3, last_sync_at: null, sync_error: null, poll_interval_override_s: 1, needs_setup: [] } })
    })
    await page.goto(wp())
    const banners = page.getByTestId('board-banners')
    await expect(banners).toContainText('Runtime paused')
    if (isMobile) {
      // the header has no pill on a phone: the More sheet's Runtime row says the state and opens the details
      await page.getByTestId('tab-more').click()
      const row = page.getByTestId('sheet-runtime')
      await expect(row).toContainText('Paused')
      await row.click()
      await expect(page.getByTestId('runtime-summary')).toContainText('Paused')
      await page.keyboard.press('Escape')
      await expect(page.getByTestId('more-sheet')).toHaveCount(0)
    } else {
      await page.getByTestId('runtime-pill').click()
      await expect(page.getByTestId('runtime-summary')).toContainText('Paused')
      await page.keyboard.press('Escape')
    }
    await page.getByTestId('banner-resume').click()
    await expect.poll(() => resumed).toBe(true)
  })

  test('sync error banner shows the GitHub message and links to settings', async ({ page }) => {
    await mockRuntime(page, (r) => { r.state = 'running'; r.sync_error = 'GitHub returned HTTP 401 for GET repos/acme/widgets: Bad credentials' })
    await page.goto(wp())
    const banners = page.getByTestId('board-banners')
    await expect(banners).toContainText('GitHub sync failed')
    await expect(banners).toContainText('Bad credentials')
    await banners.getByRole('link', { name: /settings/i }).click()
    await expect(page).toHaveURL(/\/r\/alpha\/settings$/)
  })

  test('a refused move shows the server’s explanation', async ({ page, request, isMobile }) => {
    test.skip(isMobile, 'card menus are covered on desktop')
    const detail = 'No GitHub repository is configured. Set it in Settings → Repository, or add a GitHub `origin` remote to this project, then try again.'
    await page.route('**/api/repos/alpha/issues/*/move', (route) => route.fulfill({ status: 409, json: { detail } }))
    await ensureInBacklog(request, 10) // a ticket with no board shows only on Triage (#522); #10 belongs to this spec
    await page.goto(wp())
    const first = page.getByTestId('column-backlog').getByTestId('card-10')
    await first.hover()
    await first.locator('[data-testid^="card-menu-"]').click()
    await page.getByTestId('action-send_ready').click()
    await expect(page.getByText('No GitHub repository is configured', { exact: false })).toBeVisible()
  })
})
