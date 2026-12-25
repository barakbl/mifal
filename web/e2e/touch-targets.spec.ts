// #732: every visible control on the main pages is at least 44 x 44 px on a touch device. The helper and its short
// allowlist (with reasons) live in touch-audit.ts.
import { expect, test, type Page } from '@playwright/test'
import { pnote, view } from '../src/features/knowledge/testData'
import { addFakeIssue, api, rp } from './helpers'
import { collectSmallTargets } from './touch-audit'

test.use({ colorScheme: 'light' })

test.describe('touch targets (mobile)', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile only')

  async function settle(page: Page) {
    await expect(page.locator('main, [role="main"], #root').first()).toBeVisible()
    await page.waitForLoadState('networkidle')
  }

  async function audit(page: Page, path: string) {
    await page.goto(path)
    await settle(page)
    const small = await collectSmallTargets(page)
    expect(small, `controls under 44 x 44 px on ${path}:\n${JSON.stringify(small, null, 1)}`).toEqual([])
  }

  const pages: [string, string][] = [
    ['board', rp('/w/default')],
    ['inbox', '/inbox'],
    ['daily', rp('/daily')],
    ['triage', '/triage'],
    ['global settings', '/settings'],
    ['repo settings', rp('/settings')],
    ['logs', rp('/logs')],
    ['dashboard', '/dashboard'],
    ['knowledge', rp('/knowledge')],
    ['follow-ups', rp('/follow-ups')],
  ]
  for (const [name, path] of pages) {
    test(name, async ({ page }) => {
      await audit(page, path)
    })
  }

  // The page above has a pending note only if an earlier run left one: this one always has it (the Accept checkbox, #1455).
  test('knowledge with a pending note', async ({ page }) => {
    await page.route((u) => u.pathname === '/api/repos/alpha/brain', (route) => route.fulfill({ status: 200, json: view([pnote()]) }))
    await page.goto(rp('/knowledge'))
    await expect(page.getByTestId('note-check').first()).toBeVisible()
    await settle(page)
    const small = await collectSmallTargets(page)
    expect(small, `controls under 44 x 44 px on /r/alpha/knowledge with a pending note:\n${JSON.stringify(small, null, 1)}`).toEqual([])
  })

  // Owns alpha #140 (see global-setup.ts): a fake run, so the run page is always audited.
  test('run page', async ({ page, request }) => {
    test.setTimeout(150_000)
    addFakeIssue(140, 'Touch audit run')
    await expect
      .poll(async () => (await request.post(`${api()}/issues/140/move`, { data: { to: 'ready', workflow: 'default' } })).status(), { timeout: 30_000 })
      .toBeLessThan(300)
    await expect
      .poll(async () => ((await (await request.get(`${api()}/runs?ticket=140`)).json()) as unknown[]).length, { timeout: 90_000 })
      .toBeGreaterThan(0)
    await audit(page, rp('/runs/140/1'))
  })
})
