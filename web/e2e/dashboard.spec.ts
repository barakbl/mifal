// Dashboard e2e (issues #89, #90). Each test owns one ticket number of its own, added to alpha and to eta by the test
// (a fake run in each of two repos): 151 and 152, +1000 on a retry, so a retry never meets the first try's run or PR
// (a 409 "replaces_pr" / "run_active" that hid the first error).
import { test, expect, type APIRequestContext } from '@playwright/test'
import { ETA } from './global-setup'
import { addFakeIssue, api, ownIssue, rp } from './helpers'

/** Add the ticket to alpha and eta, wait until the server has synced it, then move it to Ready and wait for its run. */
async function start(request: APIRequestContext, n: number) {
  addFakeIssue(n, `Dashboard run ${n}`)
  addFakeIssue(n, `Dashboard run ${n}`, [], ETA)
  for (const repo of ['alpha', 'eta']) {
    await expect
      .poll(async () => (await request.post(`${api(repo)}/issues/${n}/move`, { data: { to: 'ready', workflow: 'default' } })).status(), { timeout: 30_000 })
      .toBeLessThan(300)
  }
}

async function waitForRuns(request: APIRequestContext, n: number) {
  for (const repo of ['alpha', 'eta']) {
    await expect
      .poll(async () => ((await (await request.get(`${api(repo)}/runs?ticket=${n}`)).json()) as unknown[]).length, { timeout: 90_000 })
      .toBeGreaterThan(0)
  }
}
test.describe('dashboard', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop layout')

  test('opens pre-filtered from a repo, clears the filter, switches the window, opens the drawer and the run', async ({ page, request }, testInfo) => {
    const n = ownIssue(151, testInfo)
    await start(request, n)
    await waitForRuns(request, n)

    // from inside alpha: the toolbar item pre-filters to the repo
    await page.goto(rp(''))
    await page.getByTestId('nav-dashboard').click()
    await expect(page).toHaveURL(/\/dashboard\?repo=alpha$/)
    await expect(page.getByTestId('chip-repo-alpha')).toBeVisible()
    await expect(page.getByTestId('kpi-row')).toBeVisible()
    await expect(page.locator(`[data-testid="lane"][data-lane="alpha:${n}"]`)).toBeVisible({ timeout: 30_000 })
    await expect(page.locator(`[data-testid="lane"][data-lane="eta:${n}"]`)).toHaveCount(0)

    // clear the chip: both repos show
    await page.getByTestId('chip-repo-alpha').getByRole('button', { name: /remove filter/i }).click()
    await expect(page).toHaveURL(/\/dashboard$/)
    await expect(page.locator(`[data-testid="lane"][data-lane="eta:${n}"]`)).toBeVisible({ timeout: 30_000 })
    await expect(page.locator(`[data-testid="lane"][data-lane="alpha:${n}"]`)).toBeVisible()

    // switch the window; it lives in the URL and survives a reload
    await page.getByTestId('window-24h').click()
    await expect(page).toHaveURL(/win=24h/)
    await page.reload()
    await expect(page.getByTestId('window-24h')).toHaveAttribute('aria-pressed', 'true')

    // a bar opens the drawer; Open run goes to the run page
    await page.locator(`[data-testid="run-bar"][data-lane="alpha:${n}"]`).first().click()
    const drawer = page.getByTestId('run-drawer')
    await expect(drawer).toBeVisible()
    await expect(page).toHaveURL(new RegExp(`run=alpha%3A${n}%3A1`))
    await expect(drawer.getByTestId('drawer-steps')).toBeVisible()
    await drawer.getByTestId('drawer-open-run').click()
    await expect(page).toHaveURL(new RegExp(`/r/alpha/runs/${n}/1$`))
  })
})

test.describe('dashboard panels', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop layout')

  test('clicking a day zooms the timeline and the Needs you line links to the Inbox', async ({ page, request }, testInfo) => {
    const n = ownIssue(152, testInfo)
    await start(request, n)
    await waitForRuns(request, n)
    await page.goto('/dashboard')
    await expect(page.getByTestId('activity-panel')).toBeVisible({ timeout: 30_000 })
    await expect(page.getByTestId('failures-panel')).toBeVisible()
    await expect(page.getByTestId('spend-panel')).toBeVisible()

    // today's bar (the last one) zooms the timeline to today; the URL carries the range and the lanes stay
    await page.getByTestId('day-bar').last().click()
    await expect(page).toHaveURL(/win=custom&from=.+&to=/)
    await expect(page.locator(`[data-testid="lane"][data-lane="alpha:${n}"]`)).toBeVisible({ timeout: 30_000 })

    // the old "Needs you" list is replaced by one line that links to the Inbox
    await expect(page.getByTestId('dashboard-inbox-line')).toBeVisible()
    await expect(page.getByTestId('attention-item')).toHaveCount(0)

    // screenshots for the review, light and dark
    for (const scheme of ['light', 'dark'] as const) {
      await page.emulateMedia({ colorScheme: scheme })
      await page.getByTestId('panels').screenshot({ path: `test-results/dashboard-panels-1440-${scheme}.png` })
    }
  })
})

test.describe('dashboard (mobile layout)', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('is a list grouped by day with a filters sheet and no horizontal scroll', async ({ page }) => {
    await page.goto('/dashboard')
    await expect(page.getByTestId('kpi-row')).toBeVisible()
    await expect(page.getByTestId('open-filters')).toBeVisible()
    await expect(page.getByTestId('tab-dashboard')).toBeVisible()
    await expect(page.getByTestId('panels')).toBeVisible({ timeout: 30_000 })
    for (const scheme of ['light', 'dark'] as const) {
      await page.emulateMedia({ colorScheme: scheme })
      await page.getByTestId('panels').screenshot({ path: `test-results/dashboard-panels-390-${scheme}.png` })
    }
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)
    expect(overflow).toBe(false)
  })
})
