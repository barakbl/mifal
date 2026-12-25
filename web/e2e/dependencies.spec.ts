import { test, expect } from '@playwright/test'
import { card, ensureInBacklog, rp, noHorizontalScroll } from './helpers'

// Alpha's fake GitHub seeds issue #16 ("Drop Node 18 support") as blocked by #12 (see global-setup.ts).
// A ticket with no board shows only on Triage (#522), so this spec puts #16 in the Backlog first; it never moves #12.

test.describe('Dependencies', () => {
  test('a blocked card shows the Blocked by chip with a link to its blocker', async ({ page, request }) => {
    await ensureInBacklog(request, 16)
    await page.goto(rp('/w/default'))
    const chip = page.getByTestId('blocked-by-16')
    await expect(chip).toBeVisible({ timeout: 30_000 })
    await expect(chip).toContainText('Blocked by')
    const link = chip.getByRole('link', { name: '#12' })
    await expect(link).toHaveAttribute('href', 'https://github.com/acme/widgets/issues/12')
    await expect(card(page, 16)).toHaveAttribute('data-column', 'backlog')
    await expect(page.getByTestId('blocked-by-12')).toHaveCount(0)
    await noHorizontalScroll(page)
  })

  test('the issue API reports the open blocker', async ({ request }) => {
    // filled from the last sync, so give the first pass a moment
    await expect
      .poll(async () => {
        const res = await request.get('/api/repos/alpha/issues/16')
        const body = (await res.json()) as { blocked_by?: { number: number; state: string }[] }
        return body.blocked_by?.map((b) => [b.number, b.state])
      }, { timeout: 30_000 })
      .toEqual([[12, 'open']])
  })
})
