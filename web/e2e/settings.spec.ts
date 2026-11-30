import { expect, test } from '@playwright/test'
import { moreItem, noHorizontalScroll, rp } from './helpers'

test.describe('settings page', () => {
  test('shows inline errors and does not save invalid values', async ({ page }) => {
    await page.goto('/settings')
    const poll = page.getByTestId('settings-poll')
    const original = await poll.inputValue()
    await poll.fill('2')
    await expect(poll).toHaveAttribute('aria-invalid', 'true')
    await expect(page.getByRole('alert').filter({ hasText: /between 5 and 3600/i })).toBeVisible()
    await page.getByTestId('settings-save').click()
    await expect(page.getByText('Settings saved')).toHaveCount(0)
    await page.getByTestId('settings-discard').click()
    await expect(poll).toHaveValue(original)
    await expect(page.getByTestId('settings-save-bar')).toHaveCount(0)
  })

  test('guards navigation with unsaved changes (repo settings)', async ({ page }) => {
    await page.goto(rp('/settings'))
    await page.getByTestId('settings-base-branch').fill('develop')
    await (await moreItem(page, 'workflows', false)).click()
    await expect(page.getByTestId('settings-leave-dialog')).toBeVisible()
    await page.getByTestId('settings-leave-stay').click()
    await expect(page).toHaveURL(/\/r\/alpha\/settings$/)
    await (await moreItem(page, 'workflows', false)).click()
    await page.getByTestId('settings-leave-confirm').click()
    await expect(page).toHaveURL(/\/r\/alpha\/workflows$/)
  })

  test('renders repo health rows with a summary and re-checks', async ({ page }) => {
    await page.goto(rp('/settings'))
    const rows = page.getByTestId('doctor-row')
    await expect(rows.first()).toBeVisible()
    expect(await rows.count()).toBeGreaterThanOrEqual(5)
    await expect(page.getByTestId('doctor-summary')).toHaveText(/All good|\d+ issues?/)
    for (const r of await rows.all()) await expect(r).toHaveAttribute('data-status', /^(ok|warn|error)$/)
    const recheck = page.getByTestId('doctor-recheck')
    const done = page.waitForResponse((r) => r.url().endsWith('/api/repos/alpha/doctor'))
    await recheck.click()
    await done
    await expect(recheck).toBeEnabled()
  })
})

test.describe('settings page on mobile', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('stacks sections, keeps the save bar above the tab bar and does not scroll sideways', async ({ page }) => {
    await page.goto(rp('/settings'))
    await expect(page.getByTestId('settings-max-concurrent')).toBeVisible()
    expect(await noHorizontalScroll(page)).toBe(true)
    await expect(page.getByTestId('settings-nav-health')).toBeVisible()

    const input = page.getByTestId('settings-base-branch')
    await input.scrollIntoViewIfNeeded()
    await input.fill('develop')
    const bar = page.getByTestId('settings-save-bar')
    await expect(bar).toBeVisible()
    const tab = await page.getByTestId('mobile-tab-bar').boundingBox()
    // the bar slides in; wait for it to settle above the tab bar
    if (tab) await expect.poll(async () => { const b = (await bar.boundingBox())!; return b.y + b.height }).toBeLessThanOrEqual(tab.y + 1)
    await expect(page.getByTestId('settings-save')).toBeVisible()
    expect((await page.getByTestId('settings-save').boundingBox())!.height).toBeGreaterThanOrEqual(40)
    await page.getByTestId('settings-discard').click()
    expect(await noHorizontalScroll(page)).toBe(true)
  })
})
