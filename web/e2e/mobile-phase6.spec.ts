// Phase 6 on a 390 px phone (repo `eta`, shaped like eifo#174; see global-setup.ts): the Knowledge page and an
// Environment problem answered from the board's Review column.
import { expect, test } from '@playwright/test'
import { ETA } from './global-setup'
import { api, card, noHorizontalScroll, rp, wp } from './helpers'

const R = ETA.id

test.use({ viewport: { width: 390, height: 844 } })
test.describe.configure({ mode: 'serial' })

test.describe('phase 6 (mobile)', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile only')

  test('Knowledge: profile card, inbox cards and touch-sized actions; More shows the pending count', async ({ page }) => {
    await page.goto(rp('/knowledge', R))
    await expect(page.getByTestId('profile-card').getByTestId('profile-empty')).toBeVisible()
    await expect(page.getByTestId('tab-count-pending')).toHaveText('4')
    expect(await noHorizontalScroll(page)).toBe(true)
    const uv = page.locator('[data-testid^="item-k"]').filter({ hasText: 'Run the tests with uv' })
    await expect(uv.getByTestId('public-warning')).toBeVisible()
    for (const id of ['item-approve', 'item-reject', 'item-edit-btn']) {
      const b = (await uv.getByTestId(id).boundingBox())!
      expect(b.height).toBeGreaterThanOrEqual(40)
      expect(b.x + b.width).toBeLessThanOrEqual(390)
    }
    const dest = (await uv.getByTestId('item-dest').boundingBox())!
    expect(dest.x + dest.width).toBeLessThanOrEqual(390)
    // flip to Memory and approve: the note is saved, the card leaves Pending
    await uv.getByTestId('item-dest-memory').tap()
    await expect(uv.getByTestId('public-warning')).toHaveCount(0)
    await uv.getByTestId('item-approve').tap()
    await expect(page.getByText('Saved to memory')).toBeVisible()
    await expect(page.getByTestId('tab-count-pending')).toHaveText('3')
    expect(await noHorizontalScroll(page)).toBe(true)
    // the mobile tab bar's More entry carries the badge
    await expect(page.getByTestId('mobile-tab-bar')).toContainText('3')
  })

  test('Environment problem: the Review chip, Retry check… on the card, Retry check in the sheet', async ({ page, request }) => {
    const res = await request.post(`${api(R)}/issues/1/move`, { data: { to: 'ready', workflow: 'default' } })
    expect(res.status(), await res.text()).toBeLessThan(300)
    await page.goto(wp('default', R))
    await expect.poll(async () => card(page, 1).getAttribute('data-column'), { timeout: 120_000 }).toBe('review')
    const chip = page.getByTestId('chip-review')
    await chip.scrollIntoViewIfNeeded()
    await chip.tap()
    const c = page.getByTestId('column-review').getByTestId('card-1')
    await expect(c.getByTestId('review-1')).toContainText('Environment problem')
    const retry = c.getByTestId('answer-1')
    await expect(retry).toHaveText(/Retry check/)
    expect((await retry.boundingBox())!.height).toBeGreaterThanOrEqual(44)
    await retry.tap()
    const panel = page.getByTestId('review-panel')
    await expect(panel.getByTestId('review-diagnosis')).toBeVisible()
    const send = panel.getByTestId('review-send')
    const sb = (await send.boundingBox())!
    expect(sb.height).toBeGreaterThanOrEqual(44)
    expect(sb.y + sb.height).toBeLessThanOrEqual(844)
    expect(await noHorizontalScroll(page)).toBe(true)
    await send.tap()
    await expect(panel).toHaveCount(0)
    // the check runs again and fails the same way: back in Review with a second Environment problem
    await expect.poll(async () => {
      const r = (await (await request.get(`${api(R)}/runs/1/1`)).json()) as { record: { steps: { node_name: string }[] } }
      return r.record.steps.filter((s) => s.node_name === 'Environment problem').length
    }, { timeout: 90_000 }).toBe(2)
    await expect.poll(async () => card(page, 1).getAttribute('data-column'), { timeout: 30_000 }).toBe('review')
  })
})
