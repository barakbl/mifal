// The phone audit (docs/phone-audit.md, issue #735): every router page at 360, 390 and 768 px, light and dark.
// Per page, size and theme: no sideways scroll, no control under 44 x 44 px, no text cut without an ellipsis, the tab
// bar where it belongs, no console errors. Screenshots, report.json and the contact sheet land in e2e/__phone__/.
// A violation that is not in phone-audit-known.json fails the test; the reporter (phone-audit-reporter.ts) fails the
// run for a known entry that no longer happens. With PHONE_AUDIT_URL the audit only reports (no seed, no ratchet).
import fs from 'node:fs'
import path from 'node:path'
import { expect, request as pwRequest, test, type Page } from '@playwright/test'
import {
  CONTROL_SELECTOR, POPUP_SELECTOR, SAFE_AREA, SIZES, THEMES, TARGET_ALLOW, caseId, checkTabBar, ignoredConsole, judge, loadKnown, loadRoutes,
  measureClipped, measureLayout, measurePopups, measureSideways, measureTabBar, measureTargets, slug, type Result, type Violation,
} from './phone-audit-rules'
import { PHONE_DIR, RESULTS_DIR } from './phone-report'
import { saveShot } from './phone-shot'
import { mockContent, seed, type Seeded } from './phone-seed'

const LIVE = !!process.env.PHONE_AUDIT_URL
const ONLY = (process.env.PHONE_AUDIT_ROUTES ?? '').split(',').map((s) => s.trim()).filter(Boolean)
const ROUTES = loadRoutes().filter((r) => ONLY.length === 0 || ONLY.includes(r.pattern))
// `mifal phone-audit --sizes 360,390,iphone-open --themes light,dark`: only these sizes (by width or name) and themes
const csv = (v?: string) => (v ?? '').split(',').map((x) => x.trim()).filter(Boolean)
const ONLY_SIZES = csv(process.env.PHONE_AUDIT_SIZES)
const ONLY_THEMES = csv(process.env.PHONE_AUDIT_THEMES)
const KNOWN = LIVE ? [] : loadKnown()
const SEED_FILE = path.join(PHONE_DIR, 'seed.json')

let seeded: Seeded = { dailyId: null, notes: [] }

test.beforeAll(async ({ baseURL }) => {
  if (LIVE) return
  test.setTimeout(480_000) // the seed waits for fake runs: 405 s when every one of its waits runs out
  fs.mkdirSync(PHONE_DIR, { recursive: true })
  // two workers: the first one seeds, the other waits for its seed file (a poll with a deadline, never a fixed sleep)
  let fd: number | null = null
  try { fd = fs.openSync(SEED_FILE + '.lock', 'wx') } catch { fd = null }
  if (fd !== null) {
    const ctx = await pwRequest.newContext({ baseURL })
    try {
      seeded = await seed(ctx)
    } catch (e) {
      // the other worker must not wait for a seed that never comes: it gets the cause as a note instead
      seeded = { dailyId: null, notes: [`the seed failed: ${e instanceof Error ? e.message : String(e)}`] }
    } finally {
      fs.writeFileSync(SEED_FILE, JSON.stringify(seeded))
      await ctx.dispose()
      fs.closeSync(fd)
    }
  } else {
    await expect.poll(() => fs.existsSync(SEED_FILE), { timeout: 450_000 }).toBe(true) // longer than the seed's own waits together
    seeded = JSON.parse(fs.readFileSync(SEED_FILE, 'utf8')) as Seeded
  }
})

async function settle(page: Page) {
  await page.waitForLoadState('networkidle').catch(() => undefined)
  await page.evaluate(() => document.fonts.ready)
  // the loading fallbacks of every lazy page are gone
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 15_000 }).catch(() => undefined)
}

/** Waits until the boxes of `sel` are the same for 3 frames (at most 180): never for a while. */
async function stable(page: Page, sel: string) {
  await page.evaluate((sel) => new Promise<void>((resolve) => {
    let last = ''
    let same = 0
    let frames = 0
    const tick = () => {
      const now = [...document.querySelectorAll(sel)].map((e) => { const r = e.getBoundingClientRect(); return `${r.left},${r.top},${r.width},${r.height}` }).join('|')
      same = now === last ? same + 1 : 0
      last = now
      if (same >= 3 || ++frames > 180) resolve()
      else requestAnimationFrame(tick)
    }
    tick()
  }), sel)
}

/**
 * Opens each menu, select and popover of the header, the board toolbar (with its "..." row) and the first card, one after
 * the other, and measures it while it is open. Waits for the popup to appear and to go (never a fixed sleep).
 */
async function auditPopups(page: Page): Promise<Violation[]> {
  const out: Violation[] = []
  const more = page.getByTestId('board-more')
  if (await more.isVisible().catch(() => false)) await more.click({ timeout: 2000 }).catch(() => undefined)
  const triggers = ['header [aria-haspopup]', '[data-testid="board-toolbar"] [aria-haspopup]', '[data-testid^="card-menu-"]']
  const popups = page.locator(POPUP_SELECTOR)
  for (const sel of triggers) {
    const count = Math.min(await page.locator(sel).count(), sel.startsWith('[data-testid^=') ? 1 : 8)
    for (let i = 0; i < count; i++) {
      const trigger = page.locator(sel).nth(i)
      if (!(await trigger.isVisible().catch(() => false))) continue
      const label = ((await trigger.getAttribute('aria-label')) ?? (await trigger.textContent()) ?? sel).trim().replace(/\s+/g, ' ').slice(0, 30) || sel
      try { await trigger.click({ timeout: 2000 }) } catch { continue }
      try { await popups.first().waitFor({ state: 'visible', timeout: 2000 }) } catch { continue }
      // a popup that slides or zooms in is measured when it has settled: wait until its box is the same for 3 frames (at most 180), never for a while
      await stable(page, POPUP_SELECTOR)
      for (const m of await page.evaluate(measurePopups, [POPUP_SELECTOR, label] as const)) if (!out.some((o) => o.detail === m.detail)) out.push({ rule: m.rule, detail: m.detail })
      await page.keyboard.press('Escape')
      await popups.first().waitFor({ state: 'hidden', timeout: 2000 }).catch(() => undefined)
    }
  }
  return out
}

for (const size of SIZES.filter((s) => ONLY_SIZES.length === 0 || ONLY_SIZES.includes(String(s.width)) || ONLY_SIZES.includes(s.name))) {
  for (const theme of THEMES.filter((t) => ONLY_THEMES.length === 0 || ONLY_THEMES.includes(t))) {
    test.describe(`${size.name} ${theme}`, () => {
      test.use({ viewport: { width: size.width, height: size.height }, colorScheme: theme, hasTouch: size.touch, isMobile: size.mobile })
      // each size runs in its own engine: the iPhone sizes in WebKit, the others in Chromium (the other project skips them)
      test.skip(({ browserName }) => browserName !== size.engine, `${size.name} runs in ${size.engine}`)

      // a route is visited once, and once more for each of its `also` visits (the same page with other data)
      const VISITS = ROUTES.flatMap((r) => [
        { route: r, name: r.pattern, url: r.url, expect: undefined as string | undefined },
        ...(r.also ?? []).map((a) => ({ route: r, name: `${r.pattern} (${a.label})`, url: a.url, expect: a.expect })),
      ])
      for (const { route: base, name, url: visitUrl, expect: expected } of VISITS) {
        const route = { ...base, pattern: name }
        test(`${name}`, async ({ page }) => {
          const errors: string[] = []
          page.on('console', (m) => { if (m.type() === 'error' && !ignoredConsole(m.text())) errors.push(m.text()) })
          page.on('pageerror', (e) => { if (!ignoredConsole(e.message)) errors.push(e.message) })

          const url = visitUrl.replace('{daily}', seeded.dailyId ?? 'missing')
          const violations: Violation[] = []
          if (!LIVE) await mockContent(page, base.pattern)
          // animated icons move while they are measured: the iPhone sizes run without motion
          if (size.iphone) await page.emulateMedia({ reducedMotion: 'reduce' })
          const resp = await page.goto(url, { waitUntil: 'domcontentloaded' })
          if (!resp || resp.status() >= 500) violations.push({ rule: 'load', detail: `the page answered ${resp?.status() ?? 'nothing'}` })
          await settle(page)
          // the status pill of the phone covers the top right: Playwright's WebKit reports no inset, so the audit sets them
          if (size.iphone) await page.addStyleTag({ content: `:root{--safe-top:${SAFE_AREA.top}px !important;--safe-right:${SAFE_AREA.right}px !important;--safe-bottom:${SAFE_AREA.bottom}px !important;--safe-left:${SAFE_AREA.left}px !important}` })
          // the header moves items into "More" after the safe area is set: measure when the controls stopped moving
          await stable(page, `header, header *, ${CONTROL_SELECTOR}`)
          if (expected && !LIVE) await expect(page.locator(expected).first(), `${name}: the seed shows no ${expected}`).toBeVisible({ timeout: 15_000 })

          const measured = [
            ...(await page.evaluate(measureSideways)),
            ...(size.touch ? await page.evaluate(measureTargets, TARGET_ALLOW.map((a) => a.selector)) : []),
            ...(await page.evaluate(measureClipped)),
            ...(size.iphone ? await page.evaluate(measureLayout, [TARGET_ALLOW.map((a) => a.selector), CONTROL_SELECTOR] as const) : []),
          ]
          for (const m of measured) violations.push({ rule: m.rule, detail: m.detail })
          violations.push(...checkTabBar(route, size.width, await page.evaluate(measureTabBar)))
          for (const e of errors.slice(0, 3)) violations.push({ rule: 'console-error', detail: e.slice(0, 200) })

          const stem = path.join(route.area, `${slug(route.pattern)}-${size.name}-${theme}`)
          fs.mkdirSync(path.join(PHONE_DIR, route.area), { recursive: true })
          const shot = await saveShot(page, path.join(PHONE_DIR, stem), PHONE_DIR)
          if (size.iphone) violations.push(...(await auditPopups(page)))

          // an `also` visit is judged like its route: the same known failures apply
          const result: Result = { route: base.pattern, url, area: route.area, size: size.name, theme, violations, screenshot: shot }
          fs.mkdirSync(RESULTS_DIR, { recursive: true })
          fs.writeFileSync(path.join(RESULTS_DIR, `${slug(route.pattern)}-${size.name}-${theme}.json`), JSON.stringify([result]))
          test.info().annotations.push({ type: 'phone-audit-result' })

          const { failures } = judge([result], KNOWN)
          if (LIVE) {
            test.info().annotations.push(...violations.map((v) => ({ type: caseId(route.pattern, size.name, theme, v.rule), description: v.detail })))
            return
          }
          expect(failures, failures.join('\n')).toEqual([])
        })
      }
    })
  }
}
