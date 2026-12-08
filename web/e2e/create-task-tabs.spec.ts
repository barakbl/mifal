import { test, expect } from '@playwright/test'

// "Create task" with tabs (fake agents): the planner suggests a split when asked, accepting adds a tab per task, and
// saving two tasks opens both plus an umbrella. Creates its own issues (saved untriaged), never touches seeded ones.

test.describe('Create task tabs', () => {
  test('split suggestion adds tabs, blocked-by is set, and saving makes an umbrella', async ({ page }) => {
    await page.goto('/triage?repo=alpha')
    await page.getByTestId('triage-new-ticket').click()
    const tabs = page.getByRole('tablist', { name: 'Tasks' }).getByRole('tab')
    await expect(tabs).toHaveCount(1)

    const title = `Tabs ${Date.now().toString(36)}`
    await page.getByTestId('ticket-title').fill(title)
    await page.getByTestId('ticket-chat-toggle').click()
    await page.getByTestId('ticket-chat-input').fill('Please split this into parts')
    await page.getByTestId('ticket-chat-input').press('Enter')
    await expect(page.getByTestId('ticket-split')).toBeVisible({ timeout: 30_000 })
    await page.getByTestId('ticket-split-apply').click()
    await expect(tabs).toHaveCount(2)
    await tabs.nth(1).click()
    await expect(page.getByTestId('ticket-blocked-by').getByRole('checkbox').first()).toBeChecked()

    await page.getByTestId('ticket-choose-board').click()
    await page.getByTestId('ticket-save-untriaged').click()
    await expect(page.getByTestId('new-ticket-dialog')).toBeHidden({ timeout: 30_000 })
    await expect(page.getByText(`Umbrella: ${title}: part one (+1)`).first()).toBeVisible({ timeout: 30_000 })
    await expect(page.getByText(`${title}: part two`).first()).toBeVisible()
  })
})
