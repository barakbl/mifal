// Pictures for #1471 (docs/security.md): the note "Written by @name, not you" on a card and in its sheet, the question
// that asks once before a ticket of another author starts, and the dialog that connects a browser. Each at 360 px, the
// unfolded iPhone Duo and a desktop, light and dark, saved in e2e/__phone__/owner/. Nothing is started: the move that
// would follow the confirm is answered with the 401 that opens the connect dialog.
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { addFakeIssues, api, card, noHorizontalScroll, rp, wp } from './helpers'
import { PHONE_DIR } from './phone-report'
import { saveShot } from './phone-shot'

const ISSUE = 95
const SIZES = [
  { name: '360', width: 360, height: 780, mobile: true },
  { name: 'iphone-open', width: 951, height: 669, mobile: true },
  { name: 'desktop', width: 1280, height: 800, mobile: false },
] as const
const OUT = path.join(PHONE_DIR, 'owner')
const TRIAGE_ISSUE = 200 // 200-205: the Triage pictures, one ticket per size and theme (untriaged: they stay in the Triage list)

/** Waits until no finite animation or transition runs: a sheet that slides or fades in is shot when it has settled, never after a fixed sleep. */
const settled = (page: Page) => expect.poll(() => page.evaluate(() => document.getAnimations().filter((a) => a.playState === 'running' && a.effect?.getComputedTiming().endTime !== Infinity).length)).toBe(0)

for (const theme of ['light', 'dark'] as const) {
  for (const size of SIZES) {
    test.describe(`${size.name} ${theme}`, () => {
      test.use({ viewport: { width: size.width, height: size.height }, colorScheme: theme, hasTouch: size.mobile, isMobile: size.mobile })

      test('author note on Triage (list and ticket)', async ({ page }) => {
        test.setTimeout(120_000)
        const own = TRIAGE_ISSUE + (theme === 'dark' ? 1 : 0) + (size.name === '360' ? 0 : size.name === 'iphone-open' ? 2 : 4)
        addFakeIssues([{ number: own, title: `Owner shots on Triage: written by somebody else (${size.name} ${theme})`, author: 'octocat' }])
        await page.addInitScript((t) => localStorage.setItem('theme', t), theme)
        await page.goto('/triage?repo=alpha')
        const row = page.getByTestId('triage-row').filter({ hasText: `(${size.name} ${theme})` })
        await expect(row).toBeVisible({ timeout: 60_000 }) // the next sync (1 s) brings the new ticket
        await expect(row.getByTestId('author-note')).toContainText('Written by @octocat, not you')
        await settled(page)
        expect(await noHorizontalScroll(page)).toBe(true)
        await saveShot(page, path.join(OUT, `${size.name}-${theme}-5-triage-list`), OUT)

        await page.goto(rp(`/triage/${own}`))
        await expect(page.getByTestId('author-note').first()).toContainText('Written by @octocat, not you', { timeout: 60_000 })
        await settled(page)
        expect(await noHorizontalScroll(page)).toBe(true)
        await saveShot(page, path.join(OUT, `${size.name}-${theme}-6-triage-ticket`), OUT)
      })

      test('author note, confirm step and connect dialog', async ({ page, request }) => {
        const own = ISSUE + (theme === 'dark' ? 1 : 0) + (size.name === '360' ? 0 : size.name === 'iphone-open' ? 2 : 4) // its own ticket per case: a case never meets the OK of another
        addFakeIssues([{ number: own, title: `Owner shots: a ticket written by somebody else (${size.name} ${theme})`, author: 'octocat' }])
        await expect.poll(async () => (await request.post(`${api()}/issues/${own}/move`, { data: { to: 'backlog', workflow: 'default' } })).status(), { timeout: 30_000 }).toBeLessThan(300)
        // the e2e server runs with the key off; the dialog shows only for a browser that is not connected, so this page sees one
        await page.route((u) => u.pathname === '/api/owner', (route) => route.fulfill({ json: { state: 'not_connected', via: null, local_url: 'http://127.0.0.1:4995' } }))
        await page.addInitScript((t) => localStorage.setItem('theme', t), theme)
        await page.goto(wp())
        const c = card(page, own)
        await c.scrollIntoViewIfNeeded()
        await expect(c.getByTestId('author-note')).toContainText('Written by @octocat, not you')
        await saveShot(page, path.join(OUT, `${size.name}-${theme}-1-card-note`), OUT)

        await c.click()
        const sheet = page.getByTestId('issue-sheet')
        await expect(sheet.getByTestId('author-note')).toBeVisible()
        await settled(page)
        await saveShot(page, path.join(OUT, `${size.name}-${theme}-2-sheet-note`), OUT)

        // the move that follows the confirm is refused as a program without the key would be: the connect dialog opens
        await page.route((u) => u.pathname === `${api()}/issues/${own}/move`, async (route) => {
          if ((route.request().postDataJSON() as { ok_texts?: unknown }).ok_texts) {
            return route.fulfill({ status: 401, json: { detail: 'error: only the owner can do this. next: reload this page and connect this browser, or run mifal open', reason: 'owner_key_needed' } })
          }
          return route.fallback()
        })
        await sheet.getByTestId('issue-sheet-send').click()
        const confirm = page.getByTestId('author-confirm-list')
        await expect(confirm).toBeVisible()
        await expect(page.getByTestId('author-confirm-yes')).toBeInViewport({ ratio: 1 }) // the sheet has slid in
        await settled(page)
        expect(await noHorizontalScroll(page)).toBe(true)
        await saveShot(page, path.join(OUT, `${size.name}-${theme}-3-confirm`), OUT)

        await page.getByTestId('author-confirm-yes').click()
        const dialog = page.getByTestId('connect-dialog')
        await expect(dialog).toBeVisible()
        await expect(page.getByTestId('connect-confirm')).toBeInViewport({ ratio: 1 })
        await settled(page)
        expect(await noHorizontalScroll(page)).toBe(true)
        await saveShot(page, path.join(OUT, `${size.name}-${theme}-4-connect`), OUT)
      })
    })
  }
}
