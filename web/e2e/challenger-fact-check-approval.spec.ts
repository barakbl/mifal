// A fact check the Challenger wrote waits for the owner (#1265): the detail page shows the whole script with Allow and run and Deny,
// and the Inbox item opens that page. The APIs are stubbed per state. Each test runs at 360 px and at desktop width (spec-shots.ts).
import { expect, test, type Page, type Route } from '@playwright/test'
import { check, DRAFT_DETAIL, FC_DENIED, FC_HOLDS, FC_WAITING } from '../src/features/challenger/detailFixtures'
import { BUDGET_UNDER } from '../src/features/challenger/fixtures'
import { inboxFactCheck } from '../src/features/challenger/screensFixtures'
import { makeAttention } from '../src/features/inbox/fixtures'
import type { FactCheckDetail } from '../src/lib/api/types'
import { rp } from './helpers'
import { shoot, VIEWPORTS } from './spec-shots'

const json = (route: Route, body: unknown) => route.fulfill({ json: body })
const CARD = { ...DRAFT_DETAIL, linked_fact_checks: ['7'] }

async function stub(page: Page, state: { fc: FactCheckDetail; posts: string[] }) {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
  await page.route('**/api/repos/alpha/fact-checks/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (route.request().method() === 'POST') {
      state.posts.push(path.split('/').pop() ?? '')
      state.fc = path.endsWith('/approve') ? FC_HOLDS : FC_DENIED
    }
    return json(route, state.fc)
  })
  await page.route('**/api/repos/alpha/runs', (route) => json(route, []))
  await page.route('**/api/repos/alpha/challenges**', (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/repos/alpha/challenges', '')
    if (path === '/budget') return json(route, BUDGET_UNDER)
    if (path === '/last-look') return json(route, null)
    if (path === '/dropped') return json(route, { dropped: 0 })
    if (path === '/rulings') return json(route, [])
    if (/^\/\d+$/.test(path)) return json(route, CARD)
    return json(route, [CARD])
  })
  await page.route('**/api/attention', (route) => json(route, makeAttention([inboxFactCheck(Date.now())])))
}

test.describe.configure({ mode: 'serial' })

test.describe('Fact check approval', () => {
  test('the whole script is on the page, with Allow and run and Deny', async ({ page }) => {
    await stub(page, { fc: FC_WAITING, posts: [] })
    await page.goto(rp('/challenger/145'))
    await shoot(page, 'R-1265', 'challenge-detail', 'fact-check-waiting', async () => {
      await expect(page.getByTestId('fact-check')).toHaveAttribute('data-state', 'waiting')
    })
    for (const v of VIEWPORTS) {
      await page.setViewportSize({ width: v.width, height: v.height })
      const script = page.getByTestId('fact-check-script')
      await expect(script).toBeVisible()
      for (const line of FC_WAITING.script.split('\n')) await expect(script).toContainText(line)
      await expect(page.getByTestId('fact-check-proves')).toContainText('still 1200 seconds')
      await expect(page.getByTestId('fact-check-allow')).toHaveText('Allow and run')
      await expect(page.getByTestId('fact-check-deny')).toBeVisible()
      if (v.name === '360') { // a thumb can hit it; the button has a transition, so wait for the size it settles at
        await expect.poll(async () => (await page.getByTestId('fact-check-allow').boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44)
      }
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
      expect(overflow).toBeLessThanOrEqual(0)
    }
  })

  test('Allow and run sends the answer and shows the result', async ({ page }) => {
    const state = { fc: FC_WAITING, posts: [] as string[] }
    await stub(page, state)
    await page.goto(rp('/challenger/145'))
    await page.getByTestId('fact-check-allow').click()
    await expect(page.getByTestId('fact-check')).toHaveAttribute('data-state', 'holds')
    expect(state.posts).toEqual(['approve'])
    await expect(page.getByTestId('fact-check-allow')).toHaveCount(0)
  })

  test('Deny keeps the script and offers nothing more', async ({ page }) => {
    const state = { fc: FC_WAITING, posts: [] as string[] }
    await stub(page, state)
    await page.goto(rp('/challenger/145'))
    await page.getByTestId('fact-check-deny').click()
    await expect(page.getByTestId('fact-check')).toHaveAttribute('data-state', 'denied')
    expect(state.posts).toEqual(['deny'])
    await expect(page.getByTestId('fact-check-script')).toBeVisible()
    await expect(page.getByTestId('fact-check-allow')).toHaveCount(0)
  })

  test('the Inbox item opens the card page with the waiting script', async ({ page }) => {
    await stub(page, { fc: check(null, { ...FC_WAITING }), posts: [] })
    await page.goto('/inbox')
    const row = page.locator('[data-look="fact_check_approval"]')
    await shoot(page, 'R-1265', 'inbox', 'fact-check-waiting', async () => { await expect(row).toBeVisible() })
    await row.getByTestId('inbox-action').click()
    await expect(page).toHaveURL(/\/r\/alpha\/challenger\/145$/)
    await expect(page.getByTestId('fact-check')).toHaveAttribute('data-state', 'waiting')
  })
})
