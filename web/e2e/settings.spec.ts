import { expect, test } from '@playwright/test'
import { noHorizontalScroll } from './helpers'

// Settings are one shared document: keep these tests in order on a single worker.
test.describe.configure({ mode: 'serial' })

interface Settings { max_concurrent: number; poll_interval_s: number; [k: string]: unknown }

// The e2e server forces a 1 s poll (MIFAL_POLL_INTERVAL_S), which is below the 5 s the settings API accepts.
const valid = (s: Settings): Settings => ({ ...s, poll_interval_s: Math.max(5, s.poll_interval_s) })

test.describe('settings page', () => {
  test('loads, edits max concurrent runs, saves and persists across a reload', async ({ page, request }) => {
    const before = (await (await request.get('/api/settings')).json()) as Settings
    try {
      await page.goto('/settings')
      await expect(page.getByRole('heading', { name: 'Settings', level: 1 })).toBeVisible()
      const conc = page.getByTestId('settings-max-concurrent')
      await expect(conc).toHaveValue(String(before.max_concurrent))
      await expect(page.getByTestId('settings-save-bar')).toHaveCount(0)

      const target = before.max_concurrent >= 5 ? before.max_concurrent - 1 : before.max_concurrent + 1
      await conc.fill(String(target))
      if (before.poll_interval_s < 5) await page.getByTestId('settings-poll-interval').fill('30')
      await expect(page.getByTestId('settings-save-bar')).toBeVisible()
      await page.getByTestId('settings-save').click()
      await expect(page.getByText('Settings saved')).toBeVisible()
      await expect(page.getByTestId('settings-save-bar')).toHaveCount(0)

      await page.reload()
      await expect(page.getByTestId('settings-max-concurrent')).toHaveValue(String(target))
      expect(((await (await request.get('/api/settings')).json()) as Settings).max_concurrent).toBe(target)
    } finally {
      await request.put('/api/settings', { data: valid(before) })
    }
  })

  test('shows inline errors and does not save invalid values', async ({ page }) => {
    await page.goto('/settings')
    const poll = page.getByTestId('settings-poll-interval')
    const original = await poll.inputValue()
    await poll.fill('2')
    await expect(poll).toHaveAttribute('aria-invalid', 'true')
    await expect(page.getByRole('alert').filter({ hasText: /between 5 and 3600/ })).toBeVisible()
    await page.getByTestId('settings-save').click()
    await expect(page.getByText('Settings saved')).toHaveCount(0)
    await page.getByTestId('settings-discard').click()
    await expect(poll).toHaveValue(original)
    await expect(page.getByTestId('settings-save-bar')).toHaveCount(0)
  })

  test('guards navigation with unsaved changes', async ({ page }) => {
    await page.goto('/settings')
    await page.getByTestId('settings-base-branch').fill('develop')
    await page.getByTestId('nav-factories').click()
    await expect(page.getByTestId('settings-leave-dialog')).toBeVisible()
    await page.getByTestId('settings-leave-stay').click()
    await expect(page).toHaveURL(/\/settings$/)
    await page.getByTestId('nav-factories').click()
    await page.getByTestId('settings-leave-confirm').click()
    await expect(page).toHaveURL(/\/factories$/)
  })

  test('renders health rows with a summary and re-checks', async ({ page }) => {
    await page.goto('/settings')
    const rows = page.getByTestId('doctor-row')
    await expect(rows.first()).toBeVisible()
    expect(await rows.count()).toBeGreaterThanOrEqual(5)
    await expect(page.getByTestId('doctor-summary')).toHaveText(/All good|\d+ issues?/)
    for (const r of await rows.all()) await expect(r).toHaveAttribute('data-status', /^(ok|warn|error)$/)
    const recheck = page.getByTestId('doctor-recheck')
    const done = page.waitForResponse((r) => r.url().endsWith('/api/doctor'))
    await recheck.click()
    await done
    await expect(recheck).toBeEnabled()
  })
})

test.describe('settings page on mobile', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('stacks sections, keeps the save bar above the tab bar and does not scroll sideways', async ({ page }) => {
    await page.goto('/settings')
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
