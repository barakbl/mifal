// The Logs tab: reads the repo's JSON-lines server log (desktop and mobile).
import { expect, test } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

test.describe('logs', () => {
  test('the Logs page lists server lines and filters them', async ({ page, isMobile }) => {
    await page.goto(rp('/logs'))
    await expect(page.getByRole('heading', { name: 'Logs', exact: true })).toBeVisible()
    await expect(page.getByTestId('logs-list').or(page.getByTestId('logs-empty'))).toBeVisible()
    await page.getByTestId('logs-search').fill('zz-no-such-log-line-zz')
    await expect(page.getByTestId('logs-empty')).toBeVisible()
    expect(await noHorizontalScroll(page)).toBe(true)
    await expect(page.getByTestId(isMobile ? 'tab-logs' : 'nav-logs')).toHaveAttribute('aria-current', 'page')
  })
})
