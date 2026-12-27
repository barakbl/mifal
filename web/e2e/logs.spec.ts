// The Logs tab: reads the repo's JSON-lines server log (desktop and mobile).
import { expect, test } from '@playwright/test'
import { moreItem, noHorizontalScroll, rp } from './helpers'

test.describe('logs', () => {
  test('the Logs page lists server lines and filters them', async ({ page, isMobile }) => {
    await page.goto(rp('/logs'))
    await expect(page.getByRole('heading', { name: 'Logs', exact: true })).toBeVisible()
    await expect(page.getByTestId('logs-list').or(page.getByTestId('logs-empty'))).toBeVisible()
    await page.getByTestId('logs-search').fill('zz-no-such-log-line-zz')
    await expect(page.getByTestId('logs-empty')).toBeVisible()
    expect(await noHorizontalScroll(page)).toBe(true)
    await expect(await moreItem(page, 'logs', isMobile)).toHaveAttribute('aria-current', 'page')
  })

  // #1518: the cause of a fixed flaky test shows on the card of the 360 px page, without a sideways scroll
  test('the flaky panel shows the cause of a fixed test on a phone', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 780 })
    const cause = 'Two runs raced to the same step and the test expected the first one to win, so it failed one run in twenty.'
    await page.route('**/flaky-tests', (route) => route.fulfill({
      json: [{
        test_id: 'server/tests/test_some_long_file_name.py::test_a_rather_long_test_name_that_keeps_going', state: 'fixed', count: 2,
        runs: 0, load_runs: 0, first_seen: '2026-12-20T10:00:00Z', last_seen: '2026-12-26T10:00:00Z', quarantined_at: null,
        days_quarantined: null, overdue: false, fix_ticket: 1509, quarantine_passes: 0, cause, occurrences: [],
      }],
    }))
    await page.goto(rp('/logs'))
    await page.getByTestId('flaky-tab-fixed').click()
    await expect(page.getByTestId('flaky-card').getByTestId('flaky-cause')).toContainText(cause)
    expect(await noHorizontalScroll(page)).toBe(true)
  })
})
