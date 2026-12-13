import { test, expect, type Page } from '@playwright/test'
import { api, rp, wp } from './helpers'

// No page scrolls sideways at phone widths (#729). Wide content scrolls inside its own box, never the page.
const WIDTHS = [360, 390]
const PAGES: { name: string; path: string }[] = [
  { name: 'board', path: wp() },
  { name: 'knowledge', path: rp('/knowledge') },
  { name: 'daily', path: rp('/daily') },
  { name: 'follow-ups', path: rp('/follow-ups') },
  { name: 'dashboard', path: '/dashboard' },
  { name: 'settings', path: '/settings' },
  { name: 'inbox', path: '/inbox' },
  { name: 'logs', path: rp('/logs') },
  { name: 'time', path: '/time' },
  { name: 'workflows', path: rp('/workflows') },
]

/** The widest elements that stick out past the right edge, for the failure message. */
async function offenders(page: Page) {
  return page.evaluate(() =>
    [...document.querySelectorAll('body *')]
      .map((el) => ({ el, right: Math.round(el.getBoundingClientRect().right) }))
      .filter((x) => x.right > window.innerWidth)
      .sort((a, b) => b.right - a.right)
      .slice(0, 5)
      .map((x) => `${x.el.tagName.toLowerCase()}[${x.el.getAttribute('data-testid') ?? x.el.className}] right=${x.right}`),
  )
}

async function expectNoSidewaysScroll(page: Page, label: string) {
  await page.waitForLoadState('networkidle')
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)
  expect(wide, `${label} scrolls sideways: ${(await offenders(page)).join(', ')}`).toBe(false)
}

test.describe('no sideways scroll (mobile)', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile only')

  for (const width of WIDTHS) {
    test.describe(`${width}px`, () => {
      test.use({ viewport: { width, height: 780 } })

      for (const p of PAGES) {
        test(p.name, async ({ page }) => {
          await page.goto(p.path)
          await expect(page.getByTestId('mobile-tab-bar')).toBeVisible()
          await expectNoSidewaysScroll(page, p.name)
        })
      }

      test('board keeps its tab bar inside the screen and the toolbar opens More', async ({ page }) => {
        await page.goto(wp())
        const bar = page.getByTestId('mobile-tab-bar')
        await expect(bar).toBeVisible()
        await expect.poll(async () => {
          const b = await bar.boundingBox()
          return b ? b.x >= 0 && b.x + b.width <= width && b.y + b.height <= 780 : false
        }).toBe(true)
        await page.getByTestId('board-more').click()
        await expect(page.getByTestId('board-sync')).toBeVisible()
        await expectNoSidewaysScroll(page, 'board with the toolbar open')
      })

      test('a run page', async ({ page, request }) => {
        const list = async () => (await (await request.get(`${api()}/runs`)).json()) as { ticket: number | string; seq: number }[]
        if ((await list()).length === 0) {
          const res = await request.post(`${api()}/issues/10/move`, { data: { to: 'ready', workflow: 'default' } })
          expect(res.status(), await res.text()).toBeLessThan(300)
        }
        await expect.poll(async () => (await list()).length, { timeout: 60_000 }).toBeGreaterThan(0)
        const runs = await list()
        await page.goto(rp(`/runs/${runs[0].ticket}/${runs[0].seq}`))
        await expect(page.getByTestId('run-view')).toBeVisible()
        await expectNoSidewaysScroll(page, 'run page')
      })
    })
  }
})
