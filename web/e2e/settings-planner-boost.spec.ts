import { expect, test, type Page } from '@playwright/test'
import { makeDashboard, makePlannerComparison } from '../src/features/dashboard/fixtures'
import { noHorizontalScroll, rp } from './helpers'

// #1382: the "Stronger Planner" row on the Settings page and the Planner comparison on the dashboard, at 360 px and on
// desktop, light and dark, with the keyboard. The dashboard answer is built in the page (`page.route`) so the numbers are
// exact. Nothing is saved: the settings form is discarded at the end.
const VIEWPORTS = [
  { name: '360 px', size: { width: 360, height: 780 }, mobile: true },
  { name: 'desktop', size: { width: 1280, height: 800 }, mobile: false },
] as const

async function stubDashboard(page: Page) {
  const body = makeDashboard()
  body.breakdowns.planner_comparison = makePlannerComparison()
  await page.route((u) => u.pathname === '/api/dashboard', (r) => r.fulfill({ status: 200, json: body }))
}

for (const vp of VIEWPORTS) {
  for (const theme of ['light', 'dark'] as const) {
    test.describe(`stronger Planner, ${vp.name}, ${theme}`, () => {
      test.use({ viewport: vp.size, hasTouch: vp.mobile, isMobile: vp.mobile, colorScheme: theme })

      test('the setting row says what it costs and Compare is allowed beside a Coder comparison', async ({ page }, testInfo) => {
        await page.goto(rp('/settings'))
        await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
        const effort = page.getByTestId('settings-tip-effort')
        const planner = page.getByTestId('settings-planner-boost')
        await planner.scrollIntoViewIfNeeded()
        await expect(planner).toBeVisible()
        await expect(page.getByTestId('row-planner-boost')).toContainText('about twice as much per plan')
        await expect(page.getByTestId('row-planner-boost')).toContainText('Compare can run beside a Coder comparison')

        await effort.click()
        await page.getByRole('option', { name: 'Compare' }).click()
        await expect(page.getByRole('listbox')).toHaveCount(0)
        await planner.click()
        await expect(page.getByRole('option', { name: 'Compare' })).not.toHaveAttribute('aria-disabled', 'true')
        await page.getByRole('option', { name: 'Compare' }).click()
        await expect(planner).toContainText('Compare')
        await expect(page.getByTestId('row-planner-boost-conflict')).toHaveCount(0)
        expect(await noHorizontalScroll(page)).toBe(true)
        await testInfo.attach(`planner-boost-row-${vp.name}-${theme}`, { body: await page.screenshot({ fullPage: true }), contentType: 'image/png' })

        await page.getByTestId('settings-discard').click()
        await expect(planner).toContainText('Inherit (global: off)')
      })

      test('the row works with the keyboard', async ({ page }) => {
        await page.goto(rp('/settings'))
        const planner = page.getByTestId('settings-planner-boost')
        await planner.scrollIntoViewIfNeeded()
        await planner.focus()
        await expect(planner).toBeFocused()
        await page.keyboard.press('Enter')
        await expect(page.getByRole('option', { name: 'On' })).toBeVisible()
        await page.keyboard.press('Escape')
        await expect(page.getByRole('listbox')).toHaveCount(0)
        await expect(planner).toBeFocused()
      })

      test('the dashboard shows the Planner comparison with its verdict, and the size split opens with the keyboard', async ({ page }, testInfo) => {
        await stubDashboard(page)
        await page.goto('/dashboard')
        await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
        const panel = page.getByTestId('planner-comparison-panel')
        await expect(panel).toBeVisible({ timeout: 30_000 })
        await panel.scrollIntoViewIfNeeded()
        await expect(page.getByTestId('planner-verdict')).toContainText('costs $0.70 more per ticket and saves $0.90 of rework')
        await expect(page.getByTestId('planner-group-boosted')).toBeVisible()
        await expect(page.getByTestId('planner-group-stays')).toBeVisible()
        const summary = page.getByTestId('planner-sizes').locator('summary')
        await summary.focus()
        await expect(summary).toBeFocused()
        await expect(page.getByTestId('planner-size-1-3')).toBeHidden()
        await page.keyboard.press('Enter')
        await expect(page.getByTestId('planner-size-1-3')).toBeVisible()
        expect(await noHorizontalScroll(page)).toBe(true)
        await testInfo.attach(`planner-comparison-${vp.name}-${theme}`, { body: await page.screenshot({ fullPage: true }), contentType: 'image/png' })
      })
    })
  }
}
