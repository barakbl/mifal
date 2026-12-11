import { expect, test } from '@playwright/test'
import { rp } from './helpers'

// Flow f1 / R30: the repo crumb in the header opens the Daily start page from any repo screen.
for (const start of ['/workflows', '/settings', '']) {
  test(`the repo crumb opens the Daily start page from ${start || 'the board'}`, async ({ page }) => {
    await page.goto(rp(start))
    await page.locator('#crumb-repo').click()
    await expect(page).toHaveURL(/\/r\/alpha\/daily$/)
    await expect(page.getByRole('heading', { name: 'Today’s daily' })).toBeVisible()
  })
}
