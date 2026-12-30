import { test, expect, type Locator, type Page } from '@playwright/test'
import { card, ensureInBacklog, wp } from './helpers'

// Hints on a phone (#731, docs/navigation.md "Hints on a phone"): a tap on a card or link opens it, even on a label chip;
// a long-press on a badge or chip shows its hint and does not open the card. Issue #4 (mobile project's own) carries a label.

/** Press and hold in the middle of `target`; the caller lifts the finger with the returned function. */
async function pressAndHold(page: Page, target: Locator) {
  const box = await target.boundingBox()
  if (!box) throw new Error('nothing to press')
  const x = box.x + box.width / 2
  const y = box.y + box.height / 2
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] })
  return () => cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
}

for (const scheme of ['light', 'dark'] as const) {
  test.describe(`hints on a phone, ${scheme}`, () => {
    test.use({ colorScheme: scheme })

    test('a tap on a label chip opens the card', async ({ page, request }) => {
      await ensureInBacklog(request, 4)
      await page.goto(wp())
      const chip = card(page, 4).getByRole('list', { name: 'Labels' }).locator('[data-hint]').first()
      await chip.scrollIntoViewIfNeeded()
      await chip.tap()
      await expect(page).toHaveURL(/\?issue=4$/)
      await expect(page.getByTestId('hint-popover')).toHaveCount(0)
    })

    test('a long-press on a label chip shows its hint and leaves the card closed', async ({ page, request }) => {
      await ensureInBacklog(request, 4)
      await page.goto(wp())
      const chip = card(page, 4).getByRole('list', { name: 'Labels' }).locator('[data-hint]').first()
      await chip.scrollIntoViewIfNeeded()
      const lift = await pressAndHold(page, chip)
      await expect(page.getByTestId('hint-popover')).toBeVisible()
      await expect(page.getByTestId('hint-popover')).toHaveText((await chip.textContent())?.trim() ?? '')
      await lift()
      await expect(page).not.toHaveURL(/issue=/)
    })

    test('a long-press on the triage chip says how many tickets wait', async ({ page }) => {
      await page.goto(wp())
      const chip = page.getByTestId('board-triage')
      await expect(chip).toBeVisible()
      const lift = await pressAndHold(page, chip)
      await expect(page.getByTestId('hint-popover')).toContainText(/triage/i)
      await lift()
      await expect(page).toHaveURL(/\/w\//)
    })
  })
}
