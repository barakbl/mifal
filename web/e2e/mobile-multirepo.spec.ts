import { test, expect } from '@playwright/test'
import { moreItem, noHorizontalScroll, rp } from './helpers'

test.describe('multi-repo (mobile)', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile only')

  test('Repos tab opens the overview with stacked cards and no sideways scroll', async ({ page }) => {
    await page.goto(rp())
    await (await moreItem(page, 'repos', true)).tap()
    await expect(page).toHaveURL(/\/$/)
    await expect(page.locator('[data-testid="repo-card"][data-repo="alpha"]')).toBeVisible()
    await expect(page.locator('[data-testid="repo-card"][data-repo="beta"]')).toBeVisible()
    expect(await noHorizontalScroll(page)).toBe(true)
    expect((await page.getByTestId('tab-more').boundingBox())!.height).toBeGreaterThanOrEqual(44)
    await page.locator('[data-testid="repo-card"][data-repo="beta"]').getByRole('link', { name: 'beta' }).tap()
    await expect(page).toHaveURL(/\/r\/beta\/w\/[a-z0-9-]+$/)
  })

  test('the switcher is a full sheet: filter, switch, keeps the workflows page kind', async ({ page }) => {
    await page.goto(rp('/workflows'))
    const trigger = page.getByTestId('repo-switcher')
    expect((await trigger.boundingBox())!.height).toBeGreaterThanOrEqual(44)
    await trigger.tap()
    await expect(page.getByTestId('repo-switcher-input')).toBeVisible()
    expect((await page.getByTestId('repo-option-beta').boundingBox())!.height).toBeGreaterThanOrEqual(44)
    await page.getByTestId('repo-switcher-input').fill('globex')
    await expect(page.getByTestId('repo-option-alpha')).toHaveCount(0)
    await page.getByTestId('repo-option-beta').tap()
    await expect(page).toHaveURL(/\/r\/beta\/workflows$/)
    expect(await noHorizontalScroll(page)).toBe(true)
  })

  test('tab bar keeps the current repo for Board and Workflows', async ({ page }) => {
    await page.goto(rp('', 'beta'))
    await page.getByTestId('tab-more').tap()
    await page.getByTestId('sheet-workflows').tap()
    await expect(page).toHaveURL(/\/r\/beta\/workflows$/)
    await page.getByTestId('tab-board').tap()
    await expect(page).toHaveURL(/\/r\/beta\/w\/[a-z0-9-]+$/)
  })
})
