import { expect, test } from '@playwright/test'
import { rp } from './helpers'

// The Daily result page on a phone: the tablist is sticky below the 56 px header while a long transcript scrolls.
// The daily is answered from the page (`page.route`), so the check needs no seeded run.
test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

const entry = (id: number) => ({
  id, at: '2026-12-10T09:30:00', kind: 'agent_report', speaker: 'Coder', agent: 'coder', ticket: 12, in_progress: false,
  text: `Report ${id}: finished the thing, working on the next thing, blocked on nothing at all.`, data: {},
})

test('the Daily tablist stays at the top (56 px) while a long transcript scrolls', async ({ page }) => {
  await page.route((u) => u.pathname === '/api/repos/alpha/dailies/9001', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    await route.fulfill({
      json: {
        id: 9001, started_at: '2026-12-10T09:30:00', ended_at: '2026-12-10T09:44:00', duration_s: 840, status: 'done', ended_by: 'scrum_master',
        started_by: 'u1', participants: 1, items: 0, since: null, until: null, window_capped: false,
        summary: 'One agent reported.', error: null, cost_usd: 0.1, participant_list: [],
        entries: Array.from({ length: 80 }, (_, i) => entry(i + 1)), item_list: [], users: [], recap: null,
        state: { status: 'done', speaking: null, waiting_for: [], present: 0 },
      },
    })
  })
  await page.goto(rp('/dailies/9001'))
  await page.getByRole('tab', { name: 'Transcript' }).click()
  await expect(page.getByTestId('daily-transcript')).toBeVisible()
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(500)
  const tablist = page.getByRole('tablist', { name: 'Daily sections' })
  await expect.poll(async () => Math.round((await tablist.boundingBox())?.y ?? -1)).toBe(56)
})
