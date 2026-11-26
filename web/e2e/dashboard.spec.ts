// Dashboard e2e (issues #89, #90). Owns alpha #15 and eta #4 (a fake run in each of two repos; eta's test check fails by design).
import { test, expect, type APIRequestContext } from '@playwright/test'
import { api, rp } from './helpers'

async function start(request: APIRequestContext, repo: string, n: number) {
  const res = await request.post(`${api(repo)}/issues/${n}/move`, { data: { to: 'ready', workflow: 'default' } })
  expect(res.status(), await res.text()).toBeLessThan(300)
  await expect
    .poll(async () => ((await (await request.get(`${api(repo)}/runs?ticket=${n}`)).json()) as unknown[]).length, { timeout: 90_000 })
    .toBeGreaterThan(0)
}

test.describe('dashboard', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop layout')

  test('opens pre-filtered from a repo, clears the filter, switches the window, opens the drawer and the run', async ({ page, request }) => {
    await start(request, 'alpha', 15)
    await start(request, 'eta', 4)

    // from inside alpha: the toolbar item pre-filters to the repo
    await page.goto(rp(''))
    await page.getByTestId('nav-dashboard').click()
    await expect(page).toHaveURL(/\/dashboard\?repo=alpha$/)
    await expect(page.getByTestId('chip-repo-alpha')).toBeVisible()
    await expect(page.getByTestId('kpi-row')).toBeVisible()
    await expect(page.locator('[data-testid="lane"][data-lane="alpha:15"]')).toBeVisible({ timeout: 30_000 })
    await expect(page.locator('[data-testid="lane"][data-lane="eta:4"]')).toHaveCount(0)

    // clear the chip: both repos show
    await page.getByTestId('chip-repo-alpha').getByRole('button', { name: /remove filter/i }).click()
    await expect(page).toHaveURL(/\/dashboard$/)
    await expect(page.locator('[data-testid="lane"][data-lane="eta:4"]')).toBeVisible({ timeout: 30_000 })
    await expect(page.locator('[data-testid="lane"][data-lane="alpha:15"]')).toBeVisible()

    // switch the window; it lives in the URL and survives a reload
    await page.getByTestId('window-24h').click()
    await expect(page).toHaveURL(/win=24h/)
    await page.reload()
    await expect(page.getByTestId('window-24h')).toHaveAttribute('aria-pressed', 'true')

    // a bar opens the drawer; Open run goes to the run page
    await page.locator('[data-testid="run-bar"][data-lane="alpha:15"]').first().click()
    const drawer = page.getByTestId('run-drawer')
    await expect(drawer).toBeVisible()
    await expect(page).toHaveURL(/run=alpha%3A15%3A1/)
    await expect(drawer.getByTestId('drawer-steps')).toBeVisible()
    await drawer.getByTestId('drawer-open-run').click()
    await expect(page).toHaveURL(/\/r\/alpha\/runs\/15\/1$/)
  })
})

test.describe('dashboard panels', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop layout')

  test('clicking a day zooms the timeline and clicking an attention item opens the drawer', async ({ page, request }) => {
    await start(request, 'alpha', 15)
    await start(request, 'eta', 4)
    await page.goto('/dashboard')
    await expect(page.getByTestId('activity-panel')).toBeVisible({ timeout: 30_000 })
    await expect(page.getByTestId('failures-panel')).toBeVisible()
    await expect(page.getByTestId('spend-panel')).toBeVisible()

    // today's bar (the last one) zooms the timeline to today; the URL carries the range and the lanes stay
    await page.getByTestId('day-bar').last().click()
    await expect(page).toHaveURL(/win=custom&from=.+&to=/)
    await expect(page.locator('[data-testid="lane"][data-lane="alpha:15"]')).toBeVisible({ timeout: 30_000 })

    // an item that needs you opens the run drawer
    const item = page.getByTestId('attention-item').first()
    await expect(item).toBeVisible({ timeout: 30_000 })
    await item.click()
    await expect(page.getByTestId('run-drawer')).toBeVisible()
    await expect(page).toHaveURL(/run=/)
    await page.keyboard.press('Escape')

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
