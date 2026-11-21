import fs from 'node:fs'
import { expect, test } from '@playwright/test'
import { DELTA, EPSILON } from './global-setup'
import { rp } from './helpers'

// These tests share global settings and register/rename/remove delta and epsilon: keep them in order on one worker.
test.describe.configure({ mode: 'serial' })

interface Global { max_concurrent_total: number; poll_interval_s: number; [k: string]: unknown }
// The e2e server forces a 1 s poll (MIFAL_POLL_INTERVAL_S), below the 5 s the settings API accepts.
const valid = (s: Global): Global => ({ ...s, poll_interval_s: Math.max(5, s.poll_interval_s) })

test.describe('multi-repo settings', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('global defaults: loads, edits the global run cap, saves and persists across a reload', async ({ page, request }) => {
    const before = (await (await request.get('/api/settings')).json()) as Global
    try {
      await page.goto('/settings')
      await expect(page.getByRole('heading', { name: 'Settings', level: 1 })).toBeVisible()
      const conc = page.getByTestId('settings-max-total')
      await expect(conc).toHaveValue(String(before.max_concurrent_total))
      await expect(page.getByTestId('settings-save-bar')).toHaveCount(0)

      const target = before.max_concurrent_total >= 5 ? before.max_concurrent_total - 1 : before.max_concurrent_total + 1
      await conc.fill(String(target))
      if (before.poll_interval_s < 5) await page.getByTestId('settings-poll').fill('30')
      await expect(page.getByTestId('settings-save-bar')).toBeVisible()
      await page.getByTestId('settings-save').click()
      await expect(page.getByText('Settings saved')).toBeVisible()
      await expect(page.getByTestId('settings-save-bar')).toHaveCount(0)

      await page.reload()
      await expect(page.getByTestId('settings-max-total')).toHaveValue(String(target))
      expect(((await (await request.get('/api/settings')).json()) as Global).max_concurrent_total).toBe(target)
    } finally {
      await request.put('/api/settings', { data: valid(before) })
    }
  })


  test('repo override: Inherited -> Overridden -> reset, persisted per repo', async ({ page, request }) => {
    const betaBefore = await (await request.get('/api/repos/beta/settings')).json()
    await page.goto(rp('/settings'))
    const row = page.getByTestId('row-cost-cap')
    const input = page.getByTestId('settings-cost-cap')
    await expect(row.getByTestId('override-badge')).toHaveAttribute('data-overridden', 'false')
    await expect(row.getByTestId('override-badge')).toHaveText('Inherited')
    await expect(input).toHaveValue('')

    await input.fill('7')
    await expect(row.getByTestId('override-badge')).toHaveText('Overridden')
    await page.getByTestId('settings-save').click()
    await expect(page.getByText('Settings saved')).toBeVisible()
    await page.reload()
    await expect(page.getByTestId('settings-cost-cap')).toHaveValue('7')
    await expect(page.getByTestId('row-cost-cap').getByTestId('override-badge')).toHaveText('Overridden')

    // the override is alpha's only: beta still inherits
    const alpha = await (await request.get('/api/repos/alpha/settings')).json()
    expect(alpha.overrides.limits.run_max_cost_usd).toBe(7)
    expect(alpha.effective.limits.run_max_cost_usd).toBe(7)
    const beta = await (await request.get('/api/repos/beta/settings')).json()
    expect(beta.overrides).toEqual(betaBefore.overrides)
    expect(beta.effective.limits.run_max_cost_usd).not.toBe(7)

    // reset to inherited and save
    await page.getByTestId('row-cost-cap').getByTestId('override-reset').click()
    await expect(page.getByTestId('row-cost-cap').getByTestId('override-badge')).toHaveText('Inherited')
    await page.getByTestId('settings-save').click()
    await expect(page.getByText('Settings saved')).toBeVisible()
    await page.reload()
    await expect(page.getByTestId('row-cost-cap').getByTestId('override-badge')).toHaveText('Inherited')
    const after = await (await request.get('/api/repos/alpha/settings')).json()
    expect(after.overrides.limits?.run_max_cost_usd ?? null).toBeNull()
  })

  test('repo settings: detected GitHub repo, default workflow and engine rows render', async ({ page }) => {
    await page.goto(rp('/settings'))
    await expect(page.getByTestId('repo-id')).toHaveText('alpha')
    await expect(page.getByTestId('repo-github')).toContainText('acme/widgets')
    await expect(page.getByTestId('settings-default-workflow')).toBeVisible()
    await expect(page.getByTestId('settings-pause')).toBeVisible()
    await expect(page.getByTestId('danger-remove')).toBeVisible()
  })

  test('rename a repo id: the old URL is gone, the new one works; then remove it', async ({ page, request }) => {
    test.setTimeout(120_000) // hub operations are slow while other specs' runs are busy
    const add = await request.post('/api/repos', { data: { path: EPSILON.dir, explore: false } })
    expect(add.status(), await add.text()).toBe(201)
    await page.goto('/r/epsilon')
    await expect(page.getByTestId('board-repo')).toHaveText(EPSILON.slug)

    await page.goto('/settings')
    const row = page.locator('[data-testid="repo-row"][data-repo="epsilon"]')
    await expect(row).toBeVisible()
    await row.getByRole('button', { name: 'Rename epsilon' }).click()
    await page.getByTestId('rename-id').fill('epsilon-2')
    await page.getByTestId('rename-submit').click()
    await expect(page.getByTestId('rename-form')).toBeHidden({ timeout: 60_000 })
    // reload: the list reflects the new id
    await page.goto('/settings')
    const renamed = page.locator('[data-testid="repo-row"][data-repo="epsilon-2"]')
    await expect(renamed).toBeVisible()
    await expect(row).toHaveCount(0)

    await page.goto('/r/epsilon')
    await expect(page.getByTestId('repo-not-found')).toBeVisible()
    await page.goto('/r/epsilon-2')
    await expect(page.getByTestId('board-repo')).toHaveText(EPSILON.slug)
    await expect(page.getByTestId('repo-switcher')).toContainText('epsilon')

    // remove from the global settings list
    await page.goto('/settings')
    await page.locator('[data-testid="repo-row"][data-repo="epsilon-2"]').getByRole('button', { name: /^Remove / }).click()
    await expect(page.getByTestId('remove-repo-dialog')).toContainText('only unregisters')
    await page.getByTestId('remove-confirm').click()
    await expect(page.locator('[data-testid="repo-row"][data-repo="epsilon-2"]')).toHaveCount(0)
    expect((await request.get('/api/repos/epsilon-2')).status()).toBe(404)
    // files are untouched
    expect(fs.existsSync(EPSILON.dir)).toBe(true)
  })

  // regression: the list used to 404 when a rename landed between reading the rows and summarizing one of them
  test('GET /api/repos never fails while repos are being renamed', async ({ request }) => {
    const add = await request.post('/api/repos', { data: { path: DELTA.dir, explore: false } })
    expect(add.status()).toBe(201)
    let id = 'delta'
    let bad = 0
    let stop = false
    const poll = (async () => { while (!stop) { if ((await request.get('/api/repos')).status() !== 200) bad++ } })()
    for (let i = 0; i < 10; i++) {
      const next = `delta-${i}`
      expect((await request.patch(`/api/repos/${id}`, { data: { id: next } })).status()).toBe(200)
      id = next
    }
    stop = true
    await poll
    await request.delete(`/api/repos/${id}`)
    expect(bad).toBe(0)
  })

  test('remove a repo from its own settings page lands on the overview', async ({ page, request }) => {
    const add = await request.post('/api/repos', { data: { path: DELTA.dir, explore: false } })
    expect(add.status(), await add.text()).toBe(201)
    await page.goto('/r/delta/settings')
    await expect(page.getByTestId('repo-id')).toHaveText('delta')
    await page.getByTestId('settings-remove').click()
    await page.getByTestId('remove-confirm').click()
    await expect(page).toHaveURL(/\/$/)
    await expect(page.locator('[data-testid="repo-card"][data-repo="delta"]')).toHaveCount(0)
    await expect(page.locator('[data-testid="repo-card"][data-repo="alpha"]')).toBeVisible()
    expect((await request.get('/api/repos/delta')).status()).toBe(404)
  })

  test('global repos list shows alpha and beta with their state', async ({ page }) => {
    await page.goto('/settings')
    for (const id of ['alpha', 'beta']) {
      const row = page.locator(`[data-testid="repo-row"][data-repo="${id}"]`)
      await expect(row).toBeVisible()
      await expect(row.getByTestId('repo-state')).toBeVisible()
    }
    await expect(page.getByTestId('settings-add-repo')).toBeVisible()
  })
})
