import { expect, test } from '@playwright/test'
import { headerReady, moreItem, rp } from './helpers'

// beta's prod config points at the fake toggle service (server/tests/fake_toggle_service.py, seeded with
// new-checkout: off and dark-mode: on for 20 days). Mutating tests run on the desktop project only: both projects
// share the one service.
const mobileOnly = (name: string) => name === 'mobile'

test('the Toggles nav item opens one table across services', async ({ page }, info) => {
  await page.goto(rp(''))
  // the header mounts again when data arrives and would close an open menu
  if (!mobileOnly(info.project.name)) await headerReady(page)
  await (await moreItem(page, 'toggles', mobileOnly(info.project.name))).click()
  await expect(page).toHaveURL(/\/toggles$/)
  await expect(page.getByRole('heading', { name: 'Toggles' })).toBeVisible()
  await expect(page.getByTestId('toggle-row').filter({ hasText: 'new-checkout' })).toBeVisible()
  await expect(page.getByTestId('toggle-row').filter({ hasText: 'dark-mode' })).toBeVisible()
  // Toggles sits in More on both: the phone's More tab is the current one
  if (mobileOnly(info.project.name)) await expect(page.getByTestId('tab-more')).toHaveAttribute('aria-current', 'true')
  else await expect(await moreItem(page, 'toggles', false)).toHaveAttribute('aria-current', 'page')
})

test('mobile: no horizontal scroll and a reachable switch', async ({ page }, info) => {
  test.skip(!mobileOnly(info.project.name), 'mobile only')
  await page.goto('/toggles')
  await expect(page.getByTestId('toggle-row').first()).toBeVisible()
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  expect(overflow).toBeLessThanOrEqual(0)
  await expect(page.getByTestId('toggle-state-beta-dark-mode-on')).toBeVisible()
})

test('flip a toggle with the confirmation and see it in the history', async ({ page }, info) => {
  test.skip(mobileOnly(info.project.name), 'desktop only: mutates the shared service')
  await page.goto('/toggles')
  const sw = page.getByTestId('toggle-switch-beta-new-checkout')
  await expect(sw).toHaveAttribute('data-value', 'off')
  await page.getByTestId('toggle-state-beta-new-checkout-on').click()
  await expect(page.getByTestId('toggle-confirm')).toContainText('Turn on for everyone?')
  await page.getByTestId('toggle-confirm-ok').click()
  await expect(sw).toHaveAttribute('data-value', 'on')
  await page.reload() // it really changed on the service
  await expect(page.getByTestId('toggle-switch-beta-new-checkout')).toHaveAttribute('data-value', 'on')

  await page.getByTestId('toggle-history-beta-new-checkout').click()
  await expect(page.getByTestId('history-entry').first()).toContainText('Off → On')

  // put it back (no confirmation for Testers, a confirmation for Off)
  await page.keyboard.press('Escape')
  await page.getByTestId('toggle-state-beta-new-checkout-off').click()
  await page.getByTestId('toggle-confirm-ok').click()
  await expect(page.getByTestId('toggle-switch-beta-new-checkout')).toHaveAttribute('data-value', 'off')
})

test('the cleanup action shows for a toggle that has been On for 14 days', async ({ page }) => {
  await page.goto('/toggles')
  await expect(page.getByTestId('toggle-cleanup-beta-dark-mode')).toBeVisible()
  await expect(page.getByTestId('toggle-cleanup-beta-new-checkout')).toHaveCount(0)
})

test('edit the testers list; this machine is marked', async ({ page }, info) => {
  test.skip(mobileOnly(info.project.name), 'desktop only: mutates the shared service')
  await page.goto('/toggles')
  const panel = page.getByTestId('testers-panel')
  await expect(panel.getByTestId('tester-machine')).toBeVisible()
  await panel.getByTestId('tester-ip').fill('198.51.100.77')
  await panel.getByTestId('tester-label').fill('QA phone')
  await panel.getByTestId('tester-add').click()
  await panel.getByTestId('testers-save').click()
  await page.reload()
  await expect(page.getByTestId('testers-panel')).toContainText('198.51.100.77')
  await expect(page.getByLabel('Label for 198.51.100.77')).toHaveValue('QA phone')

  await page.getByRole('button', { name: 'Remove 198.51.100.77' }).click()
  await page.getByTestId('testers-save').click()
  await page.reload()
  await expect(page.getByTestId('testers-panel')).not.toContainText('198.51.100.77')
  await expect(page.getByTestId('tester-machine')).toBeVisible()
})
