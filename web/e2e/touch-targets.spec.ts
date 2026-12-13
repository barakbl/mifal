// #732: every visible control on the main pages is at least 44 x 44 px on a touch device. The helper and its short
// allowlist (with reasons) live in touch-audit.ts.
import { expect, test, type Page } from '@playwright/test'
import { api, rp } from './helpers'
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

  test('run page', async ({ page, request }) => {
    const res = await request.get(`${api()}/runs`)
    expect(res.ok()).toBe(true)
    const runs = (await res.json()) as { ticket: string | number; seq: number }[]
    test.skip(runs.length === 0, 'no run seeded on this server yet')
    await audit(page, rp(`/runs/${runs[0].ticket}/${runs[0].seq}`))
  })
})
