import { test, expect } from '@playwright/test'

// Phone usability (#655): on a touch screen Return in a chat is a new line (the Send button sends), a hint that used to be a
// hover-only `title` opens on tap, and on a desktop Enter sends. Light and dark theme, 360 px wide.

for (const scheme of ['light', 'dark'] as const) {
  test.describe(`touch, 360px, ${scheme}`, () => {
    test.use({ viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true, colorScheme: scheme })

    test('Return adds a new line in the planner chat, Send sends', async ({ page }) => {
      await page.goto('/triage?repo=alpha')
      await page.getByTestId('triage-new-ticket').click()
      await page.getByTestId('ticket-title').fill(`Phone ${Date.now().toString(36)}`)
      await page.getByTestId('ticket-chat-toggle').click()
      const input = page.getByTestId('ticket-chat-input')
      await input.fill('line one')
      await input.press('Enter')
      await expect(input).toHaveValue('line one\n')
      await input.pressSequentially('line two')
      await expect(input).toHaveValue('line one\nline two')
      await page.getByRole('button', { name: 'Send' }).click()
      await expect(input).toHaveValue('')
    })

    test('a tap on a tab bar label still navigates', async ({ page }) => {
      await page.goto('/dashboard?repo=alpha')
      await page.getByTestId('tab-board').getByText('Board').tap()
      await expect(page).not.toHaveURL(/\/dashboard/)
      await expect(page.getByTestId('hint-popover')).toHaveCount(0)
    })

    test('a former title opens on tap', async ({ page }) => {
      await page.goto('/dashboard?repo=alpha')
      const trigger = page.locator('[data-hint][role="button"]:visible').first()
      await expect(trigger).toBeVisible()
      const described = await trigger.getAttribute('aria-describedby')
      await trigger.tap()
      const pop = page.getByTestId('hint-popover')
      await expect(pop).toBeVisible()
      await expect(page.locator(`[id="${described}"]`)).toHaveText((await pop.textContent()) ?? '')
    })
  })
}

test.describe('desktop', () => {
  test('Enter sends, Shift+Enter is a new line', async ({ page }) => {
    await page.goto('/triage?repo=alpha')
    await page.getByTestId('triage-new-ticket').click()
    await page.getByTestId('ticket-title').fill(`Desk ${Date.now().toString(36)}`)
    await page.getByTestId('ticket-chat-toggle').click()
    const input = page.getByTestId('ticket-chat-input')
    await input.fill('first')
    await input.press('Shift+Enter')
    await expect(input).toHaveValue('first\n')
    await input.pressSequentially('second')
    await input.press('Enter')
    await expect(input).toHaveValue('')
  })
})
