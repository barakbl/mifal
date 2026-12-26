// The phone audit (docs/phone-audit.md, issue #735): every router page at 360, 390 and 768 px and the iPhone Duo sizes, light and dark.
// Per page, size and theme: no sideways scroll, no control under 44 x 44 px, no text cut without an ellipsis, the tab
// bar where it belongs, no console errors. Then the dialogs, sheets and menus that the page's main buttons open
// (`opens` in phone-routes.json) get the same checks inside the popup. Screenshots, report.json and the contact sheet
// land in e2e/__phone__/. A violation that is not in phone-audit-known.json fails the test; the reporter
// (phone-audit-reporter.ts) fails the run for a known entry that no longer happens. With PHONE_AUDIT_URL the audit only
// reports (no seed, no ratchet).
import fs from 'node:fs'
import path from 'node:path'
import { expect, request as pwRequest, test, type Page } from '@playwright/test'
import {
  CENTRED_POPUP_SELECTOR, CONTROL_SELECTOR, OPEN_ROOT, POPUP_SELECTOR, SAFE_AREA, SIZES, THEMES, TARGET_ALLOW, caseId, checkTabBar, ignoredConsole, judge, loadKnown, loadRoutes,
  opensAt, measureClipped, measureLayout, measurePopups, measureSideways, measureTabBar, measureTargets, slug, type Result, type RouteDef, type Violation,
} from './phone-audit-rules'
import { PHONE_DIR, RESULTS_DIR } from './phone-report'
import { saveShot } from './phone-shot'
import { mockContent, seed, showColumn, type Seeded } from './phone-seed'

const LIVE = !!process.env.PHONE_AUDIT_URL
const ONLY = (process.env.PHONE_AUDIT_ROUTES ?? '').split(',').map((s) => s.trim()).filter(Boolean)
const ROUTES = loadRoutes().filter((r) => ONLY.length === 0 || ONLY.includes(r.pattern))
// `mifal phone-audit --sizes 360,390,iphone-open --themes light,dark`: only these sizes (by width or name) and themes
const csv = (v?: string) => (v ?? '').split(',').map((x) => x.trim()).filter(Boolean)
const ONLY_SIZES = csv(process.env.PHONE_AUDIT_SIZES)
const ONLY_THEMES = csv(process.env.PHONE_AUDIT_THEMES)
const KNOWN = LIVE ? [] : loadKnown()
// a run's before/after shots (`mifal phone-audit --out`) skip the dialogs: they need the time for the pages themselves (docs/phone-audit.md)
const SKIP_OPENS = !!process.env.PHONE_AUDIT_OUT
const SEED_FILE = path.join(PHONE_DIR, 'seed.json')

let seeded: Seeded = { dailyId: null, notes: [] }

/** A run's shots show the server code of one tree (docs/phone-audit.md, "Which code is shown"): ask the started app where its code
 *  comes from before the first picture. A mismatch is written to `code-error.txt` in the out folder (the reason for the reviewer's
 *  brief) and fails the run with no shot. An app that does not tell (an older tree) passes: the harness probed its environment. */
async function checkCode(baseURL: string | undefined) {
  const want = process.env.PHONE_AUDIT_EXPECT_CODE
  if (!want || !baseURL) return
  const ctx = await pwRequest.newContext({ baseURL })
  try {
    const health = (await (await ctx.get('/api/health')).json()) as { code_dir?: string | null, code_commit?: string | null }
    const real = (p: string) => { try { return fs.realpathSync(p) } catch { return p } }
    const wantCommit = process.env.PHONE_AUDIT_EXPECT_COMMIT
    const wrongDir = !!health.code_dir && real(health.code_dir) !== real(want)
    const wrongCommit = !!wantCommit && !!health.code_commit && health.code_commit !== wantCommit
    if (wrongDir || wrongCommit) {
      const why = `the started app runs the server code of ${health.code_dir} (${health.code_commit ?? 'no commit'}), not of ${want} (${wantCommit ?? 'no commit'})`
      const out = process.env.PHONE_AUDIT_OUT
      if (out) { fs.mkdirSync(out, { recursive: true }); fs.writeFileSync(path.join(out, 'code-error.txt'), why) }
      throw new Error(why)
    }
  } finally {
    await ctx.dispose()
  }
}

test.beforeAll(async ({ baseURL }) => {
  if (LIVE) return
  await checkCode(baseURL)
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

/** Waits until the boxes of `sel` are the same for 3 frames and no finite animation or transition runs (at most 180 frames): never for a while. */
async function stable(page: Page, sel: string) {
  await page.evaluate((sel) => new Promise<void>((resolve) => {
    let last = ''
    let same = 0
    let frames = 0
    const tick = () => {
      const now = [...document.querySelectorAll(sel)].map((e) => { const r = e.getBoundingClientRect(); return `${r.left},${r.top},${r.width},${r.height}` }).join('|')
      const moving = document.getAnimations().some((an) => an.playState === 'running' && an.effect?.getComputedTiming().endTime !== Infinity)
      same = now === last && !moving ? same + 1 : 0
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

/** The safe area of the phone: Playwright's WebKit reports no inset, so the audit sets them (the status pill covers the top right). */
async function setSafeArea(page: Page) {
  await page.addStyleTag({ content: `:root{--safe-top:${SAFE_AREA.top}px !important;--safe-right:${SAFE_AREA.right}px !important;--safe-bottom:${SAFE_AREA.bottom}px !important;--safe-left:${SAFE_AREA.left}px !important}` })
}

/** The first line of an error and, from Playwright's call log, the last line that says why a click could not happen (what covers the button, that it moves). */
const shortError = (e: unknown) => {
  const lines = (e instanceof Error ? e.message : String(e)).split('\n')
  const why = [...lines].reverse().find((l) => /intercepts pointer events|not stable|not visible|not enabled|outside of the viewport/.test(l))
  return `${lines[0].slice(0, 120)}${why ? ` (${why.trim().replace(/\s+/g, ' ').slice(0, 200)})` : ''}`
}

/**
 * The "open things" pass: for each `opens` entry of the route that applies at this width, loads the page again, clicks the
 * button(s), waits for the popup, checks it like a page (inside the screen, centred, 44 px targets, no overlap, safe area, no
 * cut text, all scoped to the popup), saves a shot and closes it with Escape. A button or a popup that does not show is the
 * violation `open-failed`. It only opens: nothing is submitted.
 */
async function auditOpens(page: Page, route: RouteDef, url: string, size: (typeof SIZES)[number], stem: string, expected: string | undefined): Promise<{ violations: Violation[]; shots: { label: string; screenshot: string }[] }> {
  const violations: Violation[] = []
  const shots: { label: string; screenshot: string }[] = []
  const allow = TARGET_ALLOW.map((a) => a.selector)
  for (const open of route.opens ?? []) {
    if (!opensAt(open, size.width)) continue
    const root = open.expect ?? OPEN_ROOT
    const tag = `[${open.label}]`
    await page.goto(url, { waitUntil: 'domcontentloaded' })
    await settle(page)
    if (size.iphone) await setSafeArea(page)
    await stable(page, `header, header *, ${CONTROL_SELECTOR}`)
    if (expected) await expect(page.locator(expected).first(), `${route.pattern}: the seed shows no ${expected}`).toBeVisible({ timeout: 15_000 })
    let step = ''
    try {
      for (const sel of open.click) {
        step = `the button ${sel} did not show`
        const target = page.locator(sel).first()
        await target.waitFor({ state: 'visible', timeout: 5000 })
        step = `the click on ${sel} failed`
        await target.click({ timeout: 5000 })
      }
      step = `nothing matching ${root} opened`
      await page.locator(root).first().waitFor({ state: 'visible', timeout: 5000 })
    } catch (e) {
      if (process.env.PHONE_AUDIT_DEBUG) console.log('inert:', await page.evaluate(() => [...document.querySelectorAll('[inert]')].map((e) => e.tagName + '#' + e.id + '.' + String(e.className).slice(0, 60) + ' ' + e.getAttribute('data-testid')).join(' | ') + ' // open dialogs: ' + [...document.querySelectorAll('[role=dialog]')].map((e) => e.getAttribute('data-testid') + ':' + e.className.slice(0,40)).join(' | ')))
      if (process.env.PHONE_AUDIT_DEBUG) console.log(`open-failed ${tag}: ${e instanceof Error ? e.message : String(e)}`)
      violations.push({ rule: 'open-failed', detail: `${tag} ${step}: ${shortError(e)}` })
      continue
    }
    // a popup that slides or zooms in is measured when it has settled
    await stable(page, `${POPUP_SELECTOR}, ${root}, ${root} *`)
    const measured = [
      ...(size.touch ? await page.evaluate(measureTargets, [allow, root] as const) : []),
      ...(await page.evaluate(measureClipped, root)),
      ...(size.iphone ? await page.evaluate(measureLayout, [allow, CONTROL_SELECTOR, root] as const) : []),
      ...(await page.evaluate(measurePopups, [POPUP_SELECTOR, open.label, CENTRED_POPUP_SELECTOR, { left: size.iphone ? SAFE_AREA.left : 0, right: size.iphone ? SAFE_AREA.right : 0 }] as const)),
    ]
    for (const m of measured) {
      const detail = `${tag} ${m.detail}`
      if (!violations.some((v) => v.detail === detail)) violations.push({ rule: m.rule, detail })
    }
    shots.push({ label: open.label, screenshot: await saveShot(page, path.join(PHONE_DIR, `${stem}-${slug(open.label)}`), PHONE_DIR) })
    await page.keyboard.press('Escape')
    await page.locator(root).first().waitFor({ state: 'hidden', timeout: 5000 }).catch(() => undefined)
  }
  return { violations, shots }
}

for (const size of SIZES.filter((s) => ONLY_SIZES.length === 0 || ONLY_SIZES.includes(String(s.width)) || ONLY_SIZES.includes(s.name))) {
  for (const theme of THEMES.filter((t) => ONLY_THEMES.length === 0 || ONLY_THEMES.includes(t))) {
    test.describe(`${size.name} ${theme}`, () => {
      test.use({ viewport: { width: size.width, height: size.height }, colorScheme: theme, hasTouch: size.touch, isMobile: size.mobile })
      // each size runs in its own engine: the iPhone sizes in WebKit, the others in Chromium (the other project skips them)
      test.skip(({ browserName }) => browserName !== size.engine, `${size.name} runs in ${size.engine}`)
      // a poll of the board can still be in flight when the test ends: its mock would fail with "Test ended"
      test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: 'ignoreErrors' }) })

      // a route is visited once, and once more for each of its `also` visits (the same page with other data)
      const VISITS = ROUTES.flatMap((r) => [
        { route: r, name: r.pattern, url: r.url, expect: undefined as string | undefined, column: undefined as string | undefined },
        ...(r.also ?? []).map((a) => ({ route: r, name: `${r.pattern} (${a.label})`, url: a.url, expect: a.expect, column: a.column })),
      ])
      for (const { route: base, name, url: visitUrl, expect: expected, column } of VISITS) {
        const route = { ...base, pattern: name }
        test(`${name}`, async ({ page }) => {
          // each thing the page opens loads the page again (WebKit takes a few seconds for that)
          test.setTimeout(30_000 + 25_000 * (base.opens?.length ?? 0))
          const errors: string[] = []
          page.on('console', (m) => { if (m.type() === 'error' && !ignoredConsole(m.text())) errors.push(m.text()) })
          page.on('pageerror', (e) => { if (!ignoredConsole(e.message)) errors.push(e.message) })

          const url = visitUrl.replace('{daily}', seeded.dailyId ?? 'missing')
          const violations: Violation[] = []
          if (!LIVE) await mockContent(page, base.pattern)
          // animated icons, sheets and dialogs move while they are measured: every size runs without motion
          await page.emulateMedia({ reducedMotion: 'reduce' })
          const resp = await page.goto(url, { waitUntil: 'domcontentloaded' })
          if (!resp || resp.status() >= 500) violations.push({ rule: 'load', detail: `the page answered ${resp?.status() ?? 'nothing'}` })
          await settle(page)
          // the status pill of the phone covers the top right: Playwright's WebKit reports no inset, so the audit sets them
          if (size.iphone) await setSafeArea(page)
          // the header moves items into "More" after the safe area is set: measure when the controls stopped moving
          await stable(page, `header, header *, ${CONTROL_SELECTOR}`)
          if (expected && !LIVE) await expect(page.locator(expected).first(), `${name}: the seed shows no ${expected}`).toBeVisible({ timeout: 15_000 })

          if (column && !LIVE) { await showColumn(page, column, expected); await stable(page, `header, header *, ${CONTROL_SELECTOR}, [data-testid="column-${column}"]${expected ? `, ${expected}` : ""}`) }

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
          // the dialogs, sheets and menus behind the page's main buttons (not for an `also` visit: the same page with other data)
          let opened: { label: string; screenshot: string }[] = []
          if (!SKIP_OPENS && name === base.pattern) {
            const res = await auditOpens(page, base, url, size, stem, expected)
            violations.push(...res.violations)
            opened = res.shots
          }

          // an `also` visit is judged like its route: the same known failures apply
          const result: Result = { route: base.pattern, url, area: route.area, size: size.name, theme, violations, screenshot: shot, ...(opened.length > 0 ? { opens: opened } : {}) }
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

// #1497: the audit has no desktop size. One more Chromium test shows the "Deploy all merged" block in the Deploying column of the
// board at 1280 x 800, so the pictures of the three kinds of screens show the block. It makes no result file (no ratchet):
// it only checks that the block is in view and saves the shot. Skipped when the sizes are filtered or the audit only reports.
const BOARD = ROUTES.find((r) => r.pattern === '/r/:repo/w/:workflow')
const DESKTOP_VISIT = BOARD?.also?.find((a) => a.column === 'deploying' && a.url.endsWith('?merged=waiting'))
if (BOARD && DESKTOP_VISIT && ONLY_SIZES.length === 0 && !LIVE) {
  for (const theme of THEMES.filter((t) => ONLY_THEMES.length === 0 || ONLY_THEMES.includes(t))) {
    test.describe(`desktop ${theme}`, () => {
      test.use({ viewport: { width: 1280, height: 800 }, colorScheme: theme })
      test.skip(({ browserName }) => browserName !== 'chromium', 'the desktop picture is taken in Chromium')
      test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: 'ignoreErrors' }) })

      test('desktop deploy block', async ({ page }) => {
        await mockContent(page, BOARD.pattern)
        await page.emulateMedia({ reducedMotion: 'reduce' })
        await page.goto(DESKTOP_VISIT.url, { waitUntil: 'domcontentloaded' })
        await settle(page)
        await showColumn(page, 'deploying', DESKTOP_VISIT.expect)
        await stable(page, `header, header *, ${CONTROL_SELECTOR}`)
        fs.mkdirSync(path.join(PHONE_DIR, BOARD.area), { recursive: true })
        await saveShot(page, path.join(PHONE_DIR, BOARD.area, `${slug('desktop deploy block')}-desktop-${theme}`), PHONE_DIR)
      })
    })
  }
}
