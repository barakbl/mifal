import { test, expect } from '@playwright/test'
import { rp } from './helpers'

test('theme follows the system, toggles, and persists across reload', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.goto(rp('/factories'))
  const html = page.locator('html')
  await expect(html).toHaveClass(/dark/)

  await page.emulateMedia({ colorScheme: 'light' })
  await page.reload()
  await expect(html).not.toHaveClass(/dark/)
  await page.getByTestId('theme-toggle').click()
  await expect(html).toHaveClass(/dark/)
  await page.reload()
  await expect(html).toHaveClass(/dark/)
  await page.getByTestId('theme-toggle').click()
  await expect(html).not.toHaveClass(/dark/)
})
