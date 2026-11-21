import { test, expect, type Page } from '@playwright/test'
import { ALPHA, E2E_ROOT, GAMMA } from './global-setup'
import path from 'node:path'

// Adds `gamma` (a git repo with a GitHub-looking remote that is not registered at startup) to the shared server.
// "Explore now" stays unchecked: the explorer is a real agent run in production.
test.describe.configure({ mode: 'serial' })

async function openDialog(page: Page) {
  await page.goto('/')
  await page.getByTestId('overview-add-repo').click()
  await expect(page.getByTestId('add-repo-form')).toBeVisible()
}

test.describe('add repo', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('explore is checked by default, a bad path shows an error, a duplicate path shows the conflict', async ({ page }) => {
    await openDialog(page)
    await expect(page.getByTestId('add-repo-explore')).toBeChecked()
    await expect(page.getByTestId('add-repo-submit')).toBeDisabled()
    await expect(page.getByTestId('inspection-empty')).toBeVisible()

    const path_ = page.getByTestId('add-repo-path')
    await path_.fill(path.join(E2E_ROOT, 'origins'))
    await expect(page.getByTestId('inspect-error')).toBeVisible()
    await expect(page.getByTestId('add-repo-submit')).toBeDisabled()

    await path_.fill(ALPHA.dir)
    const conflict = page.getByTestId('inspect-conflict')
    await expect(conflict).toBeVisible()
    await expect(conflict).toContainText('already added')
    await expect(conflict.getByRole('link', { name: 'alpha' })).toBeVisible()
    await expect(page.getByTestId('add-repo-submit')).toBeDisabled()
  })

  test('autocomplete, inspection card (git + GitHub), add without exploring, lands on the new board', async ({ page }) => {
    test.setTimeout(120_000) // the server is busy with the other specs' runs: adding a repo can take a while
    await openDialog(page)
    const input = page.getByTestId('add-repo-path')
    // type the parent folder and a prefix; suggestions list matching directories
    await input.fill(`${path.join(E2E_ROOT, 'repos')}/gam`)
    const suggestion = page.getByTestId('path-suggestion').filter({ hasText: 'gamma' })
    await expect(suggestion).toBeVisible()
    await suggestion.click()
    await expect(input).toHaveValue(/gamma\/?$/)

    const card = page.getByTestId('inspection')
    await expect(card).toHaveAttribute('data-ok', 'true')
    await expect(page.getByTestId('inspect-git')).toContainText('Git work tree')
    await expect(page.getByTestId('inspect-github')).toContainText(GAMMA.slug)
    // suggested name and id come from the folder
    await expect(page.getByTestId('add-repo-id')).toHaveValue('gamma')
    await expect(page.getByTestId('add-repo-name')).toHaveValue('gamma')

    await page.getByTestId('add-repo-explore').uncheck()
    await expect(page.getByTestId('add-repo-explore')).not.toBeChecked()
    await page.getByTestId('add-repo-submit').click()

    await expect(page).toHaveURL(/\/r\/gamma\/w\/default$/, { timeout: 90_000 })
    // adding activates the seeded default workflow, so the board is usable right away (no setup screen)
    await expect(page.getByTestId('board-repo')).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Set up a workflow' })).toHaveCount(0)
    const runtime = (await (await page.request.get('/api/repos/gamma/runtime')).json()) as { active_workflows: string[] }
    expect(runtime.active_workflows).toEqual(['default'])
    await expect(page.getByTestId('repo-switcher')).toContainText('gamma')
    await expect(page.getByTestId('board-repo')).toHaveText(GAMMA.slug)
    // no explore run was started
    const runs = (await (await page.request.get('/api/repos/gamma/runs?ticket=explore')).json()) as unknown[]
    expect(runs).toHaveLength(0)
  })

  test('the new repo shows up in the overview and the switcher; adding it again conflicts', async ({ page }) => {
    await page.goto('/')
    await expect(page.locator('[data-testid="repo-card"][data-repo="gamma"]')).toBeVisible()
    await page.getByTestId('add-repo-card').click()
    await page.getByTestId('add-repo-path').fill(GAMMA.dir)
    await expect(page.getByTestId('inspect-conflict')).toContainText('already added')
    await expect(page.getByTestId('add-repo-submit')).toBeDisabled()
    // the typed path is exactly a suggested folder, so the suggestion list is closed and Escape closes the dialog
    await expect(page.getByTestId('path-suggestions')).toHaveCount(0)
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('add-repo-form')).toBeHidden()
    await page.getByTestId('repo-switcher').click()
    await expect(page.getByTestId('repo-option-gamma')).toBeVisible()
  })

  test('adding a duplicate through the API is refused with a conflict', async ({ request }) => {
    const res = await request.post('/api/repos', { data: { path: GAMMA.dir, explore: false } })
    expect(res.status()).toBe(409)
  })
})
