import { test, expect, type Page } from '@playwright/test'
import { moreItem, rp } from './helpers'
import { addRepoSurface } from './add-repo-helpers'

test.describe('repo switcher', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop popover; mobile sheet is covered in mobile.spec')

  const input = (page: Page) => page.getByTestId('repo-switcher-input')

  test('opens by click, lists repos with the current one checked, closes on Escape', async ({ page }) => {
    await page.goto(rp())
    const trigger = page.getByTestId('repo-switcher')
    await expect(trigger).toContainText('alpha')
    await expect(trigger).toContainText('acme/widgets')
    await trigger.click()
    await expect(input(page)).toBeFocused()
    await expect(page.getByTestId('repo-option-alpha')).toHaveAttribute('data-checked', 'true')
    await expect(page.getByTestId('repo-option-beta')).toHaveAttribute('data-checked', 'false')
    await expect(page.getByTestId('repo-switcher-all')).toBeVisible()
    await expect(page.getByTestId('repo-switcher-add')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(input(page)).toHaveCount(0)
  })

  test('opens with the keyboard shortcut and filters by name, owner and path', async ({ page }) => {
    await page.goto(rp())
    await expect(page.getByTestId('column-backlog')).toBeVisible()
    await page.keyboard.press('ControlOrMeta+Shift+K')
    await expect(input(page)).toBeVisible()
    await input(page).fill('globex')
    await expect(page.getByTestId('repo-option-beta')).toBeVisible()
    await expect(page.getByTestId('repo-option-alpha')).toHaveCount(0)
    await input(page).fill('acme')
    await expect(page.getByTestId('repo-option-alpha')).toBeVisible()
    await expect(page.getByTestId('repo-option-beta')).toHaveCount(0)
    await input(page).fill('repos/beta')
    await expect(page.getByTestId('repo-option-beta')).toBeVisible()
    await expect(page.getByTestId('repo-option-alpha')).toHaveCount(0)
    await input(page).fill('zzzz-nothing')
    await expect(page.getByText('No repo matches.')).toBeVisible()
    // the same shortcut closes it
    await page.keyboard.press('ControlOrMeta+Shift+K')
    await expect(input(page)).toHaveCount(0)
  })

  test('clicking the filtered repo switches and keeps the board page kind', async ({ page }) => {
    await page.goto(rp())
    await page.getByTestId('repo-switcher').click()
    await input(page).fill('beta')
    await page.getByTestId('repo-option-beta').click()
    await expect(page).toHaveURL(/\/r\/beta\/w\/default$/)
    await expect(page.getByTestId('repo-switcher')).toContainText('beta')
    await expect(page.getByTestId('board-repo')).toHaveText('globex/gadgets')
  })

  // regression: the force-mounted "All repos" footer item used to tie with the match and take Enter
  test('Enter after typing a filter switches to the top match', async ({ page }) => {
    await page.goto(rp())
    await page.getByTestId('repo-switcher').click()
    await input(page).fill('beta')
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(/\/r\/beta\/w\/default$/)
  })

  test('switching keeps the workflows page kind', async ({ page }) => {
    await page.goto(rp('/workflows'))
    await page.getByTestId('repo-switcher').click()
    await page.getByTestId('repo-option-beta').click()
    await expect(page).toHaveURL(/\/r\/beta\/workflows$/)
    await expect(await moreItem(page, 'workflows', false)).toHaveAttribute('aria-current', 'page')
    await page.keyboard.press('Escape')
    await page.getByTestId('repo-switcher').click()
    await page.getByTestId('repo-option-alpha').click()
    await expect(page).toHaveURL(/\/r\/alpha\/workflows$/)
  })

  test('settings page kind is kept; the editor falls back to the workflows list', async ({ page }) => {
    await page.goto(rp('/settings'))
    await page.getByTestId('repo-switcher').click()
    await page.getByTestId('repo-option-beta').click()
    await expect(page).toHaveURL(/\/r\/beta\/settings$/)
    await page.goto(rp('/workflows/default'))
    await expect(page.getByTestId('editor-canvas')).toBeVisible()
    await page.getByTestId('repo-switcher').click()
    await page.getByTestId('repo-option-beta').click()
    await expect(page).toHaveURL(/\/r\/beta\/workflows$/)
  })

  test('"All repos" goes to the overview and "Add repo…" opens the add dialog', async ({ page }) => {
    await page.goto(rp())
    await page.getByTestId('repo-switcher').click()
    await page.getByTestId('repo-switcher-all').click()
    await expect(page).toHaveURL(/\/$/)
    await expect(page.getByTestId('repo-switcher')).toContainText('All repos')
    await page.getByTestId('repo-switcher').click()
    await page.getByTestId('repo-switcher-add').click()
    await expect(addRepoSurface(page)).toBeVisible()
  })

  test('⌘K palette has a Repos group that switches repo', async ({ page }) => {
    await page.goto(rp('/workflows'))
    await expect(page.getByTestId('new-workflow-button')).toBeVisible()
    await page.keyboard.press('ControlOrMeta+k')
    const cmd = page.getByTestId('command-input')
    await expect(cmd).toBeVisible()
    await cmd.fill('Switch to beta')
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(/\/r\/beta\/workflows$/)
    await page.keyboard.press('ControlOrMeta+k')
    await page.getByTestId('command-input').fill('All repos')
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(/\/$/)
  })

  test('unknown repo shows a not-found state with a way back', async ({ page }) => {
    await page.goto('/r/no-such-repo')
    await expect(page.getByTestId('repo-not-found')).toBeVisible()
    await page.getByTestId('repo-not-found').getByRole('link').first().click()
    await expect(page.getByTestId('repo-grid')).toBeVisible()
  })

  test('legacy URLs redirect into the last-used repo', async ({ page }) => {
    await page.goto(rp('/workflows'))
    await expect(page.getByTestId('new-workflow-button')).toBeVisible()
    await page.goto('/workflows')
    await expect(page).toHaveURL(/\/r\/[a-z0-9-]+\/workflows$/)
  })
})
