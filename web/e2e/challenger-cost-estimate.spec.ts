// The cost estimate (#1289): one line right under "The risk" in the drawer of an open card, and "Estimated about $3 ($2 to $5), it
// cost $4.10." on an applied one. The APIs are answered from the page, so each state is exact and nothing is paid. Desktop and a
// 360 px phone, light and dark, no sideways scroll.
import { expect, test, type Page, type Route } from '@playwright/test'
import { APPLIED_DETAIL, DRAFT_DETAIL } from '../src/features/challenger/detailFixtures'
import { BUDGET_UNDER, FEW } from '../src/features/challenger/fixtures'
import { inboxYourCall } from '../src/features/challenger/screensFixtures'
import { makeAttention } from '../src/features/inbox/fixtures'
import type { ChallengeDetail } from '../src/lib/api/types'
import { rp } from './helpers'

const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body })
const SIZES = [{ name: 'desktop', width: 1280, height: 800 }, { name: 'phone', width: 360, height: 780 }]

const OPEN: ChallengeDetail = { ...DRAFT_DETAIL, cost_estimate: { text: 'About $3, usually $2 to $5. Based on 569 finished tickets in this repo.', stored: null, real_usd: null, summary: null } }
const DONE: ChallengeDetail = {
  ...APPLIED_DETAIL,
  cost_estimate: { text: null, stored: { median: 3.2, low: 2.1, high: 5, n: 569, at: '2026-12-01T00:00:00Z' }, real_usd: 4.1, summary: 'Estimated about $3 ($2 to $5), it cost $4.10.' },
}

async function stub(page: Page, cards: Record<number, ChallengeDetail>) {
  await page.route('**/api/repos/alpha/fact-checks/**', (route) => json(route, null))
  await page.route('**/api/repos/alpha/runs', (route) => json(route, []))
  await page.route('**/api/attention', (route) => json(route, makeAttention([inboxYourCall(Date.now())])))
  await page.route('**/api/repos/alpha/challenges**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/repos/alpha/challenges', '')
    if (path === '/budget') return json(route, BUDGET_UNDER)
    if (path === '/last-look') return json(route, null)
    if (path === '/dropped') return json(route, { dropped: 0 })
    const m = /^\/(\d+)$/.exec(path)
    if (m) return cards[Number(m[1])] ? json(route, cards[Number(m[1])]) : json(route, { detail: 'error: no challenge. next: open one from the board' }, 404)
    return json(route, FEW)
  })
}

for (const size of SIZES) {
  test.describe(`The cost estimate (${size.name})`, () => {
    test.use({ viewport: { width: size.width, height: size.height } })

    test('the line is right under The risk, light and dark, with no sideways scroll', async ({ page }) => {
      await stub(page, { [OPEN.id]: OPEN })
      await page.goto(rp(`/challenger/${OPEN.id}`))
      for (const theme of ['light', 'dark'] as const) {
        await page.evaluate((t) => document.documentElement.classList.toggle('dark', t === 'dark'), theme)
        const risk = page.getByTestId('plain-risk')
        const cost = page.getByTestId('plain-cost')
        await expect(cost).toHaveText(OPEN.cost_estimate!.text!)
        const [r, c] = [await risk.boundingBox(), await cost.boundingBox()]
        expect(c!.y).toBeGreaterThan(r!.y + r!.height - 1)
        expect(c!.y - (r!.y + r!.height)).toBeLessThan(60) // the next row, nothing in between
        expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
        expect(await page.getByTestId('challenge-drawer').evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
      }
    })

    test('an applied card shows what was estimated and what it cost', async ({ page }) => {
      await stub(page, { [DONE.id]: DONE })
      await page.goto(rp(`/challenger/${DONE.id}`))
      await expect(page.getByTestId('plain-cost')).toHaveText('Estimated about $3 ($2 to $5), it cost $4.10.')
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
    })
  })
}
