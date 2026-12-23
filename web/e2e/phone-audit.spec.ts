// The phone audit (docs/phone-audit.md, issue #735): every router page at 360, 390 and 768 px, light and dark.
// Per page, size and theme: no sideways scroll, no control under 44 x 44 px, no text cut without an ellipsis, the tab
// bar where it belongs, no console errors. Screenshots, report.json and the contact sheet land in e2e/__phone__/.
// A violation that is not in phone-audit-known.json fails the test; the reporter (phone-audit-reporter.ts) fails the
// run for a known entry that no longer happens. With PHONE_AUDIT_URL the audit only reports (no seed, no ratchet).
import fs from 'node:fs'
import path from 'node:path'
import { expect, request as pwRequest, test, type Page } from '@playwright/test'
import {
  SIZES, THEMES, TARGET_ALLOW, caseId, checkTabBar, ignoredConsole, judge, loadKnown, loadRoutes, measureClipped,
  measureSideways, measureTabBar, measureTargets, slug, type Result, type Violation,
} from './phone-audit-rules'
import { PHONE_DIR, RESULTS_DIR } from './phone-report'
import { saveShot } from './phone-shot'
import { mockContent, seed, type Seeded } from './phone-seed'

const LIVE = !!process.env.PHONE_AUDIT_URL
const ONLY = (process.env.PHONE_AUDIT_ROUTES ?? '').split(',').map((s) => s.trim()).filter(Boolean)
const ROUTES = loadRoutes().filter((r) => ONLY.length === 0 || ONLY.includes(r.pattern))
// `mifal phone-audit --sizes 360,390 --themes light,dark`: only these sizes (by width) and themes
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

for (const size of SIZES.filter((s) => ONLY_SIZES.length === 0 || ONLY_SIZES.includes(String(s.width)))) {
  for (const theme of THEMES.filter((t) => ONLY_THEMES.length === 0 || ONLY_THEMES.includes(t))) {
    test.describe(`${size.name} ${theme}`, () => {
      test.use({ viewport: { width: size.width, height: size.height }, colorScheme: theme, hasTouch: size.touch, isMobile: size.width < 768 })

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
          const resp = await page.goto(url, { waitUntil: 'domcontentloaded' })
          if (!resp || resp.status() >= 500) violations.push({ rule: 'load', detail: `the page answered ${resp?.status() ?? 'nothing'}` })
          await settle(page)
          if (expected && !LIVE) await expect(page.locator(expected).first(), `${name}: the seed shows no ${expected}`).toBeVisible({ timeout: 15_000 })

          const measured = [
            ...(await page.evaluate(measureSideways)),
            ...(size.touch ? await page.evaluate(measureTargets, TARGET_ALLOW.map((a) => a.selector)) : []),
            ...(await page.evaluate(measureClipped)),
          ]
          for (const m of measured) violations.push({ rule: m.rule, detail: m.detail })
          violations.push(...checkTabBar(route, size.width, await page.evaluate(measureTabBar)))
          for (const e of errors.slice(0, 3)) violations.push({ rule: 'console-error', detail: e.slice(0, 200) })

          const stem = path.join(route.area, `${slug(route.pattern)}-${size.name}-${theme}`)
          fs.mkdirSync(path.join(PHONE_DIR, route.area), { recursive: true })
          const shot = await saveShot(page, path.join(PHONE_DIR, stem), PHONE_DIR)

          // an `also` visit is judged like its route: the same known failures apply
          const result: Result = { route: base.pattern, url, area: route.area, size: size.name, theme, violations, screenshot: shot }
          fs.mkdirSync(RESULTS_DIR, { recursive: true })
          fs.writeFileSync(path.join(RESULTS_DIR, `${slug(route.pattern)}-${size.name}-${theme}.json`), JSON.stringify([result]))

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
