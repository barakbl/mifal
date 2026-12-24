// Phase 6 on a 390 px phone (repo `eta`, shaped like eifo#174; see global-setup.ts): the Knowledge page (the brain's pending diff) and an
// Environment problem answered from the board's Review column.
import { expect, test } from '@playwright/test'
import { ETA } from './global-setup'
import { api, card, noHorizontalScroll, rp, wp } from './helpers'

const R = ETA.id

test.use({ viewport: { width: 390, height: 844 } })
test.describe.configure({ mode: 'serial' })

test.describe('phase 6 (mobile)', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile only')

  test('Knowledge: profile card, pending diff cards and touch-sized controls; More shows the pending count', async ({ page }) => {
    await page.goto(rp('/knowledge', R))
    await expect(page.getByTestId('profile-card').getByTestId('profile-empty')).toBeVisible()
    await expect(page.getByTestId('approve-summary')).toHaveText('3 of 3 notes will be merged')
    expect(await noHorizontalScroll(page)).toBe(true)
    // the tab bar's More entry only shows a dot; the count sits on Knowledge inside the More sheet
    await expect(page.getByTestId('tab-more')).toHaveAccessibleName(/has new items/)
    await page.getByTestId('tab-more').tap()
    await expect(page.getByTestId('sheet-knowledge').getByTestId('nav-badge')).toHaveText('3')
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('sheet-knowledge')).toHaveCount(0)
    const uv = page.locator('[data-testid^="pending-repos/"]').filter({ hasText: 'Run the tests with uv' })
    await expect(uv.getByText('team', { exact: true })).toBeVisible()
    const check = (await uv.getByTestId('note-check').boundingBox())!
    expect(check.width).toBeGreaterThanOrEqual(24)
    expect(check.x + check.width).toBeLessThanOrEqual(390)
    // untick one: the reason field appears inside the viewport
    const prod = page.locator('[data-testid^="pending-repos/"]').filter({ hasText: 'Ask before touching production data' })
    await prod.getByTestId('note-check').uncheck()
    await prod.getByTestId('reason-other').tap()
    const reason = prod.getByTestId('reason-text')
    await reason.fill('Not for this repo')
    const rb = (await reason.boundingBox())!
    expect(rb.x).toBeGreaterThanOrEqual(0)
    expect(rb.x + rb.width).toBeLessThanOrEqual(390)
    expect(await noHorizontalScroll(page)).toBe(true)
    // the approve bar is reachable above the tab bar, with touch-sized buttons
    const approve = page.getByTestId('approve')
    await approve.scrollIntoViewIfNeeded()
    const ab = (await approve.boundingBox())!
    expect(ab.height).toBeGreaterThanOrEqual(44)
    expect(ab.x + ab.width).toBeLessThanOrEqual(390)
    await approve.tap()
    await expect(page.getByText('Brain updated')).toBeVisible()
    await expect(page.getByTestId('empty-pending')).toBeVisible()
    const obsidian = page.getByRole('list', { name: 'Notes' }).getByTestId('open-obsidian').first()
    await expect(obsidian).toBeVisible()
    expect((await obsidian.boundingBox())!.height).toBeGreaterThanOrEqual(40)
    expect(await noHorizontalScroll(page)).toBe(true)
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
