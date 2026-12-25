// The fold test (docs/phone-audit.md, #1375): an iPhone Duo is folded, unfolded and turned while a menu is open or
// closed. After every step no popup may be left without its trigger, and the menu must open again inside the screen.
// Also: the five tabs of the bottom bar are straight, and the board toolbar does not overlap from 768 to 1100 px.
import { expect, test, type Page } from '@playwright/test'
import { mockContent } from './phone-seed'
import { CONTROL_SELECTOR, POPUP_SELECTOR, SAFE_AREA, measureLayout, measurePopups } from './phone-audit-rules'

const CLOSED = { width: 466, height: 678 }
const OPEN = { width: 951, height: 669 }
const TURNED = { width: 669, height: 951 }
const STEPS = [CLOSED, OPEN, TURNED, CLOSED]

test.use({ viewport: CLOSED, hasTouch: true, isMobile: true })

const TRIGGERS = [
  { name: 'header More', page: '/r/alpha', selector: '[data-testid="nav-more"]' },
  { name: 'repo switcher', page: '/r/alpha', selector: '[data-testid="repo-switcher"]' },
  { name: 'tab bar More', page: '/r/alpha', selector: '[data-testid="tab-more"]' },
] as const

// The board is as tall as the window and never scrolls: the scrolled variants run on the settings page, whose document does.
const SCROLLING_PAGE = '/r/alpha/settings'

async function settle(page: Page, ready: 'board-toolbar' | 'header' = 'board-toolbar') {
  await page.waitForLoadState('networkidle').catch(() => undefined)
  await expect((ready === 'header' ? page.locator('header') : page.getByTestId(ready)).first()).toBeVisible({ timeout: 20_000 })
}

/** Popups on the screen whose trigger is not: a trigger marked open (or expanded) with a box must exist for each. */
const orphans = (page: Page) => page.evaluate((sel) => {
  const open = [...document.querySelectorAll('[data-popup-open], [aria-expanded="true"]')].filter((t) => t.getClientRects().length > 0)
  const popups = [...document.querySelectorAll(sel)].filter((p) => { const cs = getComputedStyle(p); const r = p.getBoundingClientRect(); return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0 && !p.closest('[data-closed]') && !p.hasAttribute('data-closed') })
  return open.length === 0 ? popups.length : 0
}, POPUP_SELECTOR)

for (const t of TRIGGERS) {
  for (const scrolled of [false, true]) {
    for (const keepOpen of [true, false]) {
      test(`${t.name}: ${keepOpen ? 'open' : 'closed'} while folding, ${scrolled ? 'scrolled down' : 'at the top'}`, async ({ page }) => {
        await page.setViewportSize(CLOSED)
        await page.goto(scrolled ? SCROLLING_PAGE : t.page, { waitUntil: 'domcontentloaded' })
        await settle(page, scrolled ? 'header' : 'board-toolbar')
        await page.addStyleTag({ content: `:root{--safe-top:${SAFE_AREA.top}px !important;--safe-right:${SAFE_AREA.right}px !important;--safe-bottom:${SAFE_AREA.bottom}px !important}` })
        const trigger = page.locator(t.selector).first()
        let open = false
        let opened = 0
        for (const [i, size] of STEPS.entries()) {
          if (i > 0) await page.setViewportSize(size)
          // the step is over when the layout of the new size has arrived: the tab bar shows below 768 px only
          await expect(page.getByTestId('mobile-tab-bar')).toBeVisible({ visible: size.width < 768 } as never).catch(() => undefined)
          if (scrolled) {
            await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
            await expect.poll(() => page.evaluate(() => window.scrollY), { message: 'the page did not scroll: the test would repeat the top variant' }).toBeGreaterThan(0)
          }
          // after the step no popup is left without its trigger
          await expect.poll(() => orphans(page), { message: `${t.name}: a popup is left without its trigger at ${size.width} x ${size.height}` }).toBe(0)
          if (!(await trigger.isVisible())) { open = false; continue } // the trigger does not exist at this size
          if (!keepOpen || !open) {
            await trigger.click()
            await page.locator(POPUP_SELECTOR).first().waitFor({ state: 'visible', timeout: 5000 })
            open = true
            opened++
          }
          // it opens (or stays) inside the screen, fully
          await page.evaluate((sel) => new Promise<void>((resolve) => {
            let last = ''; let same = 0; let n = 0
            const tick = () => { const now = [...document.querySelectorAll(sel)].map((e) => JSON.stringify(e.getBoundingClientRect())).join('|'); same = now === last ? same + 1 : 0; last = now; if (same >= 3 || ++n > 180) resolve(); else requestAnimationFrame(tick) }
            tick()
          }), POPUP_SELECTOR)
          const outside = await page.evaluate(measurePopups, [POPUP_SELECTOR, t.name] as const)
          expect(outside.map((o) => o.detail), `${t.name} at ${size.width} x ${size.height}`).toEqual([])
          if (!keepOpen) {
            await page.keyboard.press('Escape')
            await page.locator(POPUP_SELECTOR).first().waitFor({ state: 'hidden', timeout: 5000 }).catch(() => undefined)
            open = false
          }
        }
        expect(opened, `${t.name} never opened: the test checked nothing`).toBeGreaterThan(0)
      })
    }
  }
}

test('the five tabs of the bottom bar are straight: icon on one line, label on one line, none higher than the bar', async ({ page }) => {
  await page.goto('/r/alpha', { waitUntil: 'domcontentloaded' })
  await settle(page)
  const tabs = await page.evaluate(() => {
    const bar = document.querySelector('[data-testid="mobile-tab-bar"] ul')!.getBoundingClientRect()
    return [...document.querySelectorAll('[data-testid="mobile-tab-bar"] li')].map((li) => {
      const a = li.firstElementChild!.getBoundingClientRect()
      const svg = li.querySelector('svg')!.getBoundingClientRect()
      const label = [...li.querySelectorAll('span')].reverse().find((s) => (s.textContent ?? '').trim() && s.children.length === 0)!.getBoundingClientRect()
      return { barTop: bar.top, barHeight: bar.height, top: a.top, height: a.height, iconTop: svg.top, iconBottom: svg.bottom, labelTop: label.top, labelHeight: label.height }
    })
  })
  expect(tabs).toHaveLength(5)
  for (const t of tabs) expect(t.height).toBeLessThanOrEqual(t.barHeight + 0.5)
  for (const t of tabs) {
    expect(Math.abs(t.iconTop - tabs[0].iconTop), 'the icons are on one line').toBeLessThan(1)
    expect(Math.abs(t.labelTop - tabs[0].labelTop), 'the labels are on one line').toBeLessThan(1)
    expect(t.labelHeight, 'a label is one line').toBeLessThan(20)
  }
})

for (const width of [768, 951, 1100]) {
  test(`the board toolbar does not overlap at ${width} px on touch, and shows the repo name`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 })
    await page.goto('/r/alpha', { waitUntil: 'domcontentloaded' })
    await settle(page)
    const found = await page.evaluate(measureLayout, [[], CONTROL_SELECTOR] as const)
    const toolbar = found.filter((m) => m.rule === 'overlap').map((m) => m.detail)
    expect(toolbar).toEqual([])
    const name = await page.getByTestId('board-repo').evaluate((el) => ({ shown: el.getBoundingClientRect().width, full: el.scrollWidth }))
    expect(name.shown).toBeGreaterThanOrEqual(Math.min(name.full, 60))
  })
}

// A Hint's invisible 44 px touch area must never sit over a control the Hint wraps: a tap at the centre of such a control
// has to reach the control itself, not the wrapper (#1375 review).
for (const url of ['/r/alpha', '/inbox', '/r/alpha/ideas', '/r/alpha/triage', '/dashboard']) {
  test(`a tap reaches the control inside a Hint on ${url}`, async ({ page }) => {
    await page.goto(url, { waitUntil: 'domcontentloaded' })
    await page.waitForLoadState('networkidle').catch(() => undefined)
    const hit = await page.evaluate(() => {
      const bad: string[] = []
      let checked = 0
      for (const wrapper of document.querySelectorAll<HTMLElement>('[data-hint]')) {
        for (const c of wrapper.querySelectorAll<HTMLElement>('a[href], button, input, select, textarea')) {
          const r = c.getBoundingClientRect()
          if (r.width === 0 || r.height === 0 || getComputedStyle(c).pointerEvents === 'none') continue
          c.scrollIntoView({ block: 'center', inline: 'center' })
          const r2 = c.getBoundingClientRect()
          const top = document.elementFromPoint(r2.left + r2.width / 2, r2.top + r2.height / 2)
          if (!top) continue
          checked++
          if (top !== c && !c.contains(top) && !top.contains(c)) bad.push(`${c.tagName.toLowerCase()} "${(c.textContent ?? '').trim().slice(0, 30)}" is covered by ${top.tagName.toLowerCase()}`)
          else if (top === wrapper) bad.push(`${c.tagName.toLowerCase()} is covered by its Hint`)
        }
      }
      return { bad, checked }
    })
    expect(hit.bad).toEqual([])
    if (url === '/r/alpha') expect(hit.checked, "the board has a control inside a Hint").toBeGreaterThan(0)
  })
}

// #1441: the Knowledge page's bar sticks inside its box; on a touch screen as wide as the unfolded iPhone (951 px, above md) the
// boxes must go away too, or a box that starts low pins the bar on the home indicator.
test('Knowledge: the approve bar keeps out of the safe area on the unfolded iPhone wherever the pending notes start, also while discarding', async ({ page }) => {
  await page.setViewportSize(OPEN)
  await mockContent(page, '/r/:repo/knowledge')
  await page.goto('/r/alpha/knowledge', { waitUntil: 'domcontentloaded' })
  await page.addStyleTag({ content: `:root{--safe-top:${SAFE_AREA.top}px !important;--safe-right:${SAFE_AREA.right}px !important;--safe-bottom:${SAFE_AREA.bottom}px !important}` })
  await expect(page.getByTestId('approve-bar')).toBeVisible({ timeout: 20_000 })
  expect(await page.evaluate(() => matchMedia('(pointer: coarse)').matches), 'the test needs a coarse pointer').toBe(true)
  const limit = OPEN.height - SAFE_AREA.bottom
  const bottom = (id: string) => page.getByTestId(id).evaluate((e) => e.getBoundingClientRect().bottom)
  // a spacer above the Brain section moves the first pending note down; `top` is where the first note starts
  const place = (top: number) => page.evaluate((want) => {
    document.querySelector('[data-testid="e2e-spacer"]')?.remove()
    window.scrollTo(0, 0)
    const first = document.querySelector('ul[aria-label="Pending notes"] > li') as HTMLElement
    const section = document.querySelector('[data-testid="knowledge-brain"]') as HTMLElement
    const spacer = document.createElement('div')
    spacer.setAttribute('data-testid', 'e2e-spacer')
    section.parentElement?.insertBefore(spacer, section.parentElement.firstChild)
    spacer.style.height = '0px'
    spacer.style.height = `${Math.max(0, want - first.getBoundingClientRect().top)}px`
    window.scrollTo(0, 0)
  }, top)
  for (const top of [OPEN.height - 120, OPEN.height - 60, OPEN.height - 10]) {
    await place(top)
    await expect.poll(() => bottom('approve-bar'), { message: `the bar is on the safe area with the first note at ${top}` }).toBeLessThanOrEqual(limit)
    await page.getByTestId('discard-all').click()
    await expect(page.getByTestId('discard-confirm-button')).toBeVisible()
    for (const id of ['discard-cancel', 'discard-confirm-button']) {
      await expect.poll(() => bottom(id), { message: `${id} is on the safe area with the first note at ${top}` }).toBeLessThanOrEqual(limit)
    }
    await page.getByTestId('discard-cancel').click()
    await expect(page.getByTestId('discard-confirm-button')).toBeHidden()
  }
})
