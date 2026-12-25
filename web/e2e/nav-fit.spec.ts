// The app's frame fits its content (#222): the desktop header is one row that never wraps or overlaps from 1024 px up,
// and the phone tab bar has five readable tabs. jsdom has no layout, so the width assertions live here.
import { expect, test, type Page } from '@playwright/test'
import { headerReady, rp, wp } from './helpers'

const WIDTHS = [1024, 1280, 1440, 1728]
const PAGES: [string, string][] = [
  ['Board', wp()],
  ['a run page', rp('/runs/7/1')],
  ['Knowledge', rp('/knowledge')],
  ['Follow-ups', rp('/follow-ups')],
  ['Ideas', rp('/ideas')],
  ['Challenger', rp('/challenger')],
  ['Logs', rp('/logs')],
  ['Workflows', rp('/workflows')],
  ['Settings', rp('/settings')],
]

/** Measures the header: one row of one height, nothing scrolling sideways, nothing overlapping, no wrapped text. */
async function measureHeader(page: Page) {
  return page.evaluate(() => {
    const header = document.querySelector('header')!
    const row = header.firstElementChild as HTMLElement
    const rects = [...row.children]
      .map((el) => ({ el: el as HTMLElement, r: el.getBoundingClientRect() }))
      .filter(({ r }) => r.width > 0 && r.height > 0)
      .sort((a, b) => a.r.left - b.r.left)
    let overlap = false
    for (let i = 1; i < rects.length; i++) if (rects[i].r.left < rects[i - 1].r.right - 1) overlap = true
    // every interactive item in the row is single-line: its height is that of one line of text plus padding
    const items = [...row.querySelectorAll<HTMLElement>('a, button')].filter((el) => el.getBoundingClientRect().width > 0 && !el.closest('[inert]') && el !== row.firstElementChild)
    const tallest = Math.max(...items.map((el) => el.getBoundingClientRect().height))
    const tops = new Set(items.filter((el) => el.closest('nav')).map((el) => Math.round(el.getBoundingClientRect().top)))
    return {
      headerScroll: [header.scrollWidth, header.clientWidth],
      rowScroll: [row.scrollWidth, row.clientWidth],
      rowHeight: row.getBoundingClientRect().height,
      overlap,
      tallest,
      navRows: tops.size,
      switcherWidth: document.querySelector('[data-testid="repo-switcher"]')!.getBoundingClientRect().width,
      switcherText: document.querySelector('[data-testid="repo-switcher"]')!.textContent,
    }
  })
}

test.describe('desktop header', () => {
  for (const scheme of ['light', 'dark'] as const) {
    for (const width of WIDTHS) {
      for (const [name, path] of PAGES) {
        test(`${name} at ${width}px (${scheme}): one row, no overflow, no overlap`, async ({ page }) => {
          await page.emulateMedia({ colorScheme: scheme })
          await page.setViewportSize({ width, height: 900 })
          await page.goto(path)
          await expect(page.getByTestId('nav-more')).toBeVisible()
          // wait for the repo name and the runtime pill: the widest the header gets
          await expect(page.getByTestId('repo-switcher')).toContainText('alpha', { timeout: 20_000 })
          await expect(page.getByTestId('runtime-pill')).toBeVisible()
          const m = await measureHeader(page)
          expect(m.headerScroll[0]).toBeLessThanOrEqual(m.headerScroll[1])
          expect(m.rowScroll[0]).toBeLessThanOrEqual(m.rowScroll[1])
          expect(m.rowHeight).toBe(56)
          expect(m.overlap).toBe(false)
          expect(m.tallest).toBeLessThanOrEqual(36) // nothing is two lines tall
          expect(m.navRows).toBe(1)
          expect(m.switcherWidth).toBeGreaterThanOrEqual(120) // the repo name stays readable
          expect(m.switcherText).toContain('alpha')
        })
      }
    }
  }

  test('the More menu opens by keyboard, moves, and returns focus on Escape; every destination is two actions away', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto(rp('/knowledge'))
    await headerReady(page) // the header mounts again when the page has loaded, which would close a menu opened before
    const more = page.getByTestId('nav-more')
    await more.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByTestId('more-menu')).toBeVisible()
    for (const id of ['workflows', 'logs', 'settings', 'toggles', 'skills', 'global-settings']) await expect(page.getByTestId(`nav-${id}`)).toBeVisible()
    await page.keyboard.press('ArrowDown')
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('more-menu')).toHaveCount(0)
    await expect(more).toBeFocused()
    await more.click()
    await page.getByTestId('nav-logs').click()
    await expect(page).toHaveURL(/\/r\/alpha\/logs$/)
  })

  test('at 1024px the last primary links move into More instead of wrapping', async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 900 })
    await page.goto(rp('/logs'))
    await headerReady(page)
    await expect(page.getByTestId('nav-more')).toBeVisible()
    const shown = await page.locator('header nav > a').count()
    expect(shown).toBeGreaterThanOrEqual(1)
    await page.getByTestId('nav-more').click()
    await expect(page.getByTestId('more-menu')).toBeVisible() // count() does not wait: the menu mounts a moment after the click
    // whatever is not shown as a link is in the menu
    for (const id of ['inbox', 'board', 'dashboard', 'knowledge', 'followups', 'ideas']) {
      const inBar = await page.locator(`header nav > a[data-testid="nav-${id}"]`).count()
      const inMenu = await page.locator(`[data-testid="more-menu"] [data-testid="nav-${id}"]`).count()
      expect(inBar + inMenu, id).toBe(1)
    }
  })
})

test.describe('phone tab bar', () => {
  for (const width of [360, 390]) {
    test(`${width}px: five tabs, no cut label, nothing off-screen`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 })
      await page.goto(rp('/knowledge'))
      const bar = page.getByTestId('mobile-tab-bar')
      await expect(bar).toBeVisible()
      const tabs = bar.locator('li > a, li > button')
      await expect(tabs).toHaveCount(5)
      const m = await bar.evaluate((el) => {
        const list = el.querySelector('ul')!
        const items = [...el.querySelectorAll<HTMLElement>('li > a, li > button')].map((t) => {
          const label = t.querySelector<HTMLElement>('span:last-child')!
          const r = t.getBoundingClientRect()
          return { cut: label.scrollWidth > label.clientWidth, left: r.left, right: r.right, height: r.height }
        })
        return { scroll: [list.scrollWidth, list.clientWidth], items, vw: document.documentElement.clientWidth }
      })
      expect(m.scroll[0]).toBeLessThanOrEqual(m.scroll[1])
      for (const t of m.items) {
        expect(t.cut).toBe(false)
        expect(t.left).toBeGreaterThanOrEqual(0)
        expect(t.right).toBeLessThanOrEqual(m.vw)
        expect(t.height).toBeGreaterThanOrEqual(44)
      }
      // Knowledge is inside More on the phone
      await expect(page.getByTestId('tab-more')).toHaveAttribute('aria-current', 'true')
    })
  }

  test('More opens a sheet with the rest; every destination is two taps away', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 800 })
    await page.goto(rp('/knowledge'))
    await page.getByTestId('tab-more').click()
    await expect(page.getByTestId('more-sheet')).toBeVisible()
    for (const id of ['runtime', 'knowledge', 'followups', 'ideas', 'workflows', 'logs', 'settings', 'toggles', 'skills', 'global-settings']) {
      const item = page.getByTestId(`sheet-${id}`)
      await expect(item).toBeVisible()
      expect((await item.boundingBox())!.height).toBeGreaterThanOrEqual(44)
    }
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('more-sheet')).toHaveCount(0)
    await expect(page.getByTestId('tab-more')).toBeFocused()
    await page.getByTestId('tab-more').click()
    await page.getByTestId('sheet-followups').click()
    await expect(page).toHaveURL(/\/r\/alpha\/follow-ups$/)
    await expect(page.getByTestId('tab-more')).toHaveAttribute('aria-current', 'true')
  })
})
