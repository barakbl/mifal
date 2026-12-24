// Phase 5 on a 375 px phone: the board's Review column and the full-height review panel. Issue 22 ([fake:ask]) belongs
// to this spec (see global-setup.ts).
import { expect, test } from '@playwright/test'
import { api, card, noHorizontalScroll, setAutonomy, wp } from './helpers'

test.use({ viewport: { width: 375, height: 740 } })

test.describe('review (mobile)', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile only')

  test('Review column chip, the waiting card, and answering in a full-height sheet', async ({ page, request }) => {
    // at the default autonomy 3 the Planner's `ask` becomes `code`: only at 1 or 2 does the run wait for the answers
    await setAutonomy(request, 22, 2)
    const res = await request.post(`${api()}/issues/22/move`, { data: { to: 'ready', workflow: 'default' } })
    expect(res.status(), await res.text()).toBeLessThan(300)
    await page.goto(wp())
    await expect.poll(async () => card(page, 22).getAttribute('data-column'), { timeout: 60_000 }).toBe('review')

    const chip = page.getByTestId('chip-review')
    await chip.scrollIntoViewIfNeeded()
    await chip.tap()
    await expect(chip).toHaveAttribute('aria-selected', 'true')
    const column = page.getByTestId('column-review')
    await expect(column).toBeVisible()
    const c = column.getByTestId('card-22')
    await expect(c.getByTestId('review-22')).toContainText('Questions · 2')
    const answer = c.getByTestId('answer-22')
    expect((await answer.boundingBox())!.height).toBeGreaterThanOrEqual(44)
    expect(await noHorizontalScroll(page)).toBe(true)

    await answer.tap()
    const panel = page.getByTestId('review-panel')
    await expect(panel).toBeVisible()
    const box = (await panel.boundingBox())!
    expect(box.x).toBeLessThanOrEqual(1)
    expect(box.width).toBeGreaterThanOrEqual(374)
    expect(box.height).toBeGreaterThanOrEqual(739)
    expect(await noHorizontalScroll(page)).toBe(true)
    // every action is reachable and touch sized
    const send = panel.getByTestId('review-send')
    for (const id of ['review-send', 'review-close', 'review-backlog']) {
      const b = (await panel.getByTestId(id).boundingBox())!
      expect(b.height).toBeGreaterThanOrEqual(44)
      expect(b.x + b.width).toBeLessThanOrEqual(375)
    }
    await panel.getByTestId('answer-0').fill('1.234,56 €')
    await panel.getByTestId('answer-1').fill('Use the locale of the account')
    // the pinned footer stays on screen while typing
    const sb = (await send.boundingBox())!
    expect(sb.y + sb.height).toBeLessThanOrEqual(740)
    await send.tap()
    await expect(panel).toHaveCount(0)
    await expect.poll(async () => card(page, 22).getAttribute('data-column'), { timeout: 90_000 }).toBe('done')
  })
})
