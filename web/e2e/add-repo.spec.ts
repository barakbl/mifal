import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { test, expect, type Page } from '@playwright/test'
import { GAMMA } from './global-setup'

// Adds `gamma` (a git repo with a GitHub-looking remote that is not registered at startup) to the shared server.
// "Explore now" stays unchecked: the explorer is a real agent run in production.
// Add repo is a column workspace on desktop (#1056, design 1014): the folder browser only reads under the home folder, so
// gamma is made there, as a copy of the harness's repo with the same GitHub remote.
test.describe.configure({ mode: 'serial' })

const HOME_DIR = '~/mifal-e2e-add-repo-gamma'
const DIR = path.join(os.homedir(), 'mifal-e2e-add-repo-gamma')
const GAMMA_DIR = path.join(DIR, 'gamma')

function seedGamma() {
  fs.rmSync(DIR, { recursive: true, force: true })
  fs.mkdirSync(GAMMA_DIR, { recursive: true })
  fs.writeFileSync(path.join(GAMMA_DIR, 'README.md'), '# gizmos\n')
  const git = (...args: string[]) => execFileSync('git', ['-c', 'user.name=e2e', '-c', 'user.email=e2e@example.com', '-c', 'commit.gpgsign=false', ...args], { cwd: GAMMA_DIR, stdio: 'ignore' })
  git('init', '-q', '-b', 'main')
  git('add', '.')
  git('commit', '-q', '-m', 'init')
  git('remote', 'add', 'origin', `https://github.com/${GAMMA.slug}.git`)
}

async function openDialog(page: Page) {
  await page.goto('/')
  await page.getByTestId('overview-add-repo').click()
  await expect(page.getByTestId('add-repo-workspace')).toBeVisible()
}

test.describe('add repo', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test.beforeAll(async ({ playwright }, info) => {
    seedGamma()
    const api = await playwright.request.newContext({ baseURL: info.project.use.baseURL })
    await api.delete('/api/repos/gamma') // left by an earlier run on a reused server
    await api.dispose()
  })
  test.afterAll(async ({ playwright }, info) => {
    const api = await playwright.request.newContext({ baseURL: info.project.use.baseURL })
    await api.delete('/api/repos/gamma')
    await api.dispose()
    fs.rmSync(DIR, { recursive: true, force: true })
  })

  test('the workspace opens on home; a path outside ~ is refused in plain words', async ({ page }) => {
    await openDialog(page)
    await expect(page.getByTestId('folder-column').first()).toBeVisible()
    await expect(page.getByTestId('folder-panel')).toBeVisible()

    const path_ = page.getByTestId('add-repo-path')
    // outside home on any machine: the e2e root is a temp folder, and on a runner the temp folder can be inside home
    await path_.fill('/usr/share')
    await path_.press('Enter')
    const refused = page.getByTestId('browser-outside_home')
    await expect(refused).toBeVisible()
    await expect(refused).toContainText('Outside your home folder')
    await expect(page.getByTestId('panel-name')).toHaveText('Pick a folder under ~')
    await expect(page.getByRole('dialog')).not.toContainText('/usr/share') // no absolute path in the wording

    await path_.fill('/usr')
    await path_.press('Enter')
    await expect(refused).toBeVisible()
  })

  test('autocomplete (R51), the verdict of a git repo with a GitHub remote, add without exploring, lands on the new board', async ({ page }) => {
    test.setTimeout(120_000) // the server is busy with the other specs' runs: adding a repo can take a while
    await openDialog(page)
    const input = page.getByTestId('add-repo-path')
    // type the parent folder and a prefix; suggestions list matching directories
    await input.fill(`${HOME_DIR}/gam`)
    const suggestion = page.getByTestId('path-suggestion').filter({ hasText: 'gamma' })
    await expect(suggestion).toBeVisible()
    await suggestion.click()
    await expect(input).toHaveValue(`${HOME_DIR}/gamma`)

    // picking a suggestion shows the folder: its columns and what mifal can do with it
    const ready = page.getByTestId('offer-add')
    await expect(ready).toBeVisible()
    await expect(ready).toContainText('Ready to add')
    await expect(ready).toContainText(GAMMA.slug)
    await expect(page.getByTestId('folder-column')).toHaveCount(3) // home, mifal-e2e-add-repo-gamma, gamma
    // the name comes from the folder
    await expect(page.getByTestId('add-repo-name')).toHaveValue('gamma')
    await expect(page.getByTestId('add-repo-explore')).toBeChecked()

    await page.getByTestId('add-repo-explore').uncheck()
    await expect(page.getByTestId('add-repo-explore')).not.toBeChecked()
    await expect(page.getByTestId('choose-folder')).toBeEnabled()
    await page.getByTestId('choose-folder').click()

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

  test('the new repo shows up in the overview and the switcher; its folder reads "Already added"', async ({ page }) => {
    await page.goto('/')
    await expect(page.locator('[data-testid="repo-card"][data-repo="gamma"]')).toBeVisible()
    await page.getByTestId('add-repo-card').click()
    const path_ = page.getByTestId('add-repo-path')
    await path_.fill(`${HOME_DIR}/gamma`)
    await path_.press('Enter')
    const added = page.getByTestId('offer-added')
    await expect(added).toContainText('Already added')
    await expect(page.getByTestId('open-repo')).toBeVisible()
    await expect(page.getByTestId('choose-folder')).toHaveCount(0)
    // the typed path is exactly a folder, so the suggestion list is closed and Escape closes the dialog
    await expect(page.getByTestId('path-suggestions')).toHaveCount(0)
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('add-repo-workspace')).toBeHidden()
    await page.getByTestId('repo-switcher').click()
    await expect(page.getByTestId('repo-option-gamma')).toBeVisible()
  })

  test('adding a duplicate through the API is refused with a conflict', async ({ request }) => {
    const res = await request.post('/api/repos', { data: { path: GAMMA_DIR, explore: false } })
    expect(res.status()).toBe(409)
  })
})
