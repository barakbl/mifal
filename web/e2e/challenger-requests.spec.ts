// A look asks the owner for a web page or more budget (#1264, docs/challenger.md "Looks"): the whole URL as text, Allow and
// Deny, and the Inbox item that opens the page. Desktop and a 360 px phone. The APIs are answered from the page.
import { expect, test, type Page, type Route } from '@playwright/test'
import { LONG_URL, REQUESTS_ANSWERED, REQUESTS_DETAIL } from '../src/features/challenger/detailFixtures'
import { BUDGET_UNDER } from '../src/features/challenger/fixtures'
import { inboxYourCall } from '../src/features/challenger/screensFixtures'
import { makeAttention } from '../src/features/inbox/fixtures'
import type { ChallengeDetail } from '../src/lib/api/types'
import { rp } from './helpers'

const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body })
const SIZES = [{ name: 'desktop', width: 1280, height: 800 }, { name: 'phone', width: 360, height: 780 }]

async function stub(page: Page, card: ChallengeDetail, answers: { id: number; answer: string }[]) {
  await page.route('**/api/repos/alpha/challenges**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/repos/alpha/challenges', '')
    if (path === '/budget') return json(route, BUDGET_UNDER)
    if (path === '/last-look') return json(route, null)
    if (path === '/dropped') return json(route, { dropped: 0 })
    const m = /^\/(\d+)\/requests\/(\d+)\/answer$/.exec(path)
    if (m) {
      const body = route.request().postDataJSON() as { answer: string }
      answers.push({ id: Number(m[2]), answer: body.answer })
      const mine = card.requests!.find((r) => r.id === Number(m[2]))!
      card = {
        ...card,
        requests: card.requests!.map((r) => (r.id === mine.id ? { ...r, state: body.answer === 'allow' ? 'allowed' : 'denied', answered_by: 'owner', answered_at: '2026-12-20T12:05:00Z' } : r)),
      }
      const left = card.requests!.filter((r) => r.state === 'open').length
      return json(route, { request: card.requests!.find((r) => r.id === mine.id), open_requests: left, second_look: null })
    }
    if (/^\/\d+$/.test(path)) return json(route, card)
    return json(route, [card])
  })
}

for (const size of SIZES) {
  test.describe(`The Challenger asks (${size.name})`, () => {
    test.use({ viewport: { width: size.width, height: size.height } })

    test('the page shows the whole URL as text, and Allow and Deny answer', async ({ page }) => {
      const answers: { id: number; answer: string }[] = []
      await stub(page, REQUESTS_DETAIL, answers)
      await page.goto(rp(`/challenger/${REQUESTS_DETAIL.id}`))
      const url = page.getByTestId('request-url')
      await expect(url).toBeVisible()
      await expect(url).toHaveText(LONG_URL)
      await expect(page.getByTestId('requests').getByRole('link')).toHaveCount(0)
      await expect(page.getByTestId('request-amount')).toContainText('$3.00')
      // the URL wraps inside the screen: no sideways scroll
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true)
      for (const id of ['request-allow', 'request-deny']) {
        const box = await page.getByTestId(id).first().boundingBox()
        if (size.name === 'phone') expect(box!.height).toBeGreaterThanOrEqual(44)
      }
      await page.getByTestId('request').first().getByTestId('request-allow').click()
      await expect(page.getByTestId('request').first()).toHaveAttribute('data-state', 'allowed')
      await page.getByTestId('request').nth(1).getByTestId('request-deny').click()
      await expect(page.getByTestId('request').nth(1)).toHaveAttribute('data-state', 'denied')
      expect(answers).toEqual([{ id: 1, answer: 'allow' }, { id: 2, answer: 'deny' }])
      await expect(page.getByTestId('request-allow')).toHaveCount(0)
    })

    test('answered requests show their state and why a page failed', async ({ page }) => {
      await stub(page, REQUESTS_ANSWERED, [])
      await page.goto(rp(`/challenger/${REQUESTS_ANSWERED.id}`))
      await expect(page.getByTestId('request-reason')).toContainText('not text (image/png)')
      await expect(page.getByTestId('request-allow')).toHaveCount(0)
    })

    test('the Inbox item opens the page of the card', async ({ page }) => {
      const base = inboxYourCall(Date.now())
      const item = { ...base, id: 'r145', link: '/r/alpha/challenger/145', challenger: { ...base.challenger!, look: 'requests' as const, request_count: 2 } }
      await page.route((u) => u.pathname === '/api/attention', (r) => json(r, makeAttention([item])))
      await stub(page, REQUESTS_DETAIL, [])
      await page.goto('/inbox')
      const row = page.locator('[data-look="requests"]')
      await expect(row).toBeVisible()
      await expect(row.getByTestId('inbox-requests')).toContainText('2 requests wait')
      await row.getByTestId('inbox-action').click()
      await expect(page).toHaveURL(/\/r\/alpha\/challenger\/145$/)
      await expect(page.getByTestId('request-url')).toHaveText(LONG_URL)
    })
  })
}
