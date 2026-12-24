// The text of a row in the Design Studio never gets squeezed to a letter or two per line (#1411): the screen name in the Changes
// card, the name on an approve card and the text of a version. jsdom has no layout, so this measures in Chromium. The bug shows only
// at some card widths, so each row is set to every width from 240 to 700 px in 10 px steps. The studio API is stubbed. No timers.
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const ISSUE = 1411
const WIDTHS = Array.from({ length: 47 }, (_, i) => 240 + i * 10)
const LONG = 'Supercalifragilisticexpialidocious'.repeat(2)

const FIRST = ['Experiment', 'Dashboard', 'Settings', 'Billing', 'Invoice', 'Profile', 'Orders', 'Reports', 'Members', 'Alerts', 'Archive', 'Imports', 'Exports', 'Webhooks', 'Sessions', 'Audit', 'Rules', 'Labels', 'Teams', 'Quotas']
const shot = (file: string) => ({ state: 'Default', file, reached: true, override: '' })
const screenOf = (screen: string, status: string, p: Record<string, unknown> = {}) => ({
  screen, status, reason: '', version: 'v2', open_items: 0, states: [shot(`${screen}.png`)], ...p,
})
const REVIEWS: (Record<string, unknown>)[] = [{}, { review: 'reviewed', reviewed_in: 'v2' }, { review: 'changed', reviewed_in: 'v2' }, { review: 'clean', reviewed_in: 'v2' }]
const STATUSES = ['not reviewed', 'has open items', 'approved', 'not needed']

/** every status × every review badge, then a state not reached and a screen reopened by a later version, with and without a badge */
function screensFor(long?: string) {
  const out: Record<string, unknown>[] = []
  let i = 0
  for (const status of STATUSES) {
    for (const review of REVIEWS) {
      const extra: Record<string, unknown> = { ...review }
      if (status === 'has open items') { extra.open_items = 1; extra.reason = 'a pin on the list is open' }
      if (status === 'not needed') extra.reason = 'Covered by another screen'
      out.push(screenOf(`${FIRST[i++]} list`, status, extra))
    }
  }
  out.push(screenOf(`${FIRST[i++]} list`, 'not reviewed'))
  out.push(screenOf(`${FIRST[i++]} list`, 'has open items', { open_items: 1, reason: 'changed by v2: the Save button moved into the footer', review: 'changed', reviewed_in: 'v2' }))
  out.push(screenOf(`${FIRST[i++]} list`, 'has open items', { open_items: 1, reason: 'changed by v2: the Save button moved into the footer' }))
  if (long) out.push(screenOf(long, 'has open items', { open_items: 1, review: 'changed', reviewed_in: 'v2' }))
  return out
}
const NOSHOT = `${FIRST[16]} list`
const version = (id: string, summary: string) => ({ id, kind: 'build', from_version: null, job: 'j1', cost_usd: 1.2, summary, unreached: [], shots_checked: true, created_at: '2026-12-01T10:00:00Z' })
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const plan = {
  rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Chips above the board', direction: 'Saved searches as chips', round: 1 }] }],
  current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5,
}

async function stub(page: Page, o: { long?: string } = {}) {
  const screens = screensFor(o.long)
  const versions = [version('v1', 'First look'), version('v2', 'Moved Save into the footer'), version('v3', o.long ?? 'Saved chips'), version('v4', 'Tidied the list')]
  const published = [{ option: 'a', version: 1, url: 'https://x.github.io/r/demos/1411/a/1/', state: 'live', publish_id: 'p1', error: null, removing: false }]
  await page.route(/\/screenshots\//, (route) => route.fulfill({ contentType: 'image/png', body: PNG }))
  await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), async (route) => {
    const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
    const json = (body: unknown) => route.fulfill({ json: body })
    if (route.request().method() !== 'GET') return route.fulfill({ status: 405, json: { detail: 'stubbed' } })
    if (p === '') {
      return json({
        ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Rows', body: '', budget_usd: 5, spent_usd: 1.2, remaining_usd: 3.8,
        paused: false, jobs: [], options: [{ id: 'a', versions: versions.map((v) => v.id) }],
      })
    }
    if (p === '/brief') return json({ markdown: '# Rows\n<!-- has-ui: true -->\n\n## Screens\n- **Board**: the list\n', has_ui: true, approved: true, comment_url: null, demos_exist: true })
    if (p === '/options') return json(plan)
    if (p.endsWith('/screens')) return json({ screens, version: 'v4' })
    if (p.endsWith('/finish-gate')) return json({ can_finish: false, review_version: 'v4', blockers: [], carried: 0, missing_shots: [{ screen: NOSHOT, state: 'Error', why: 'needs the server to refuse' }], open_questions: 0, unapproved: [] })
    if (p.endsWith('/pins')) return json([])
    if (p.endsWith('/published')) return json({ published, folder_url: null })
    if (p.endsWith('/review')) return json({ review: null, findings: [], gate: { can_finish: false, review_version: null, blockers: [] }, shots: { status: 'ok', error: '', shots: [], made_at: '2026-12-01T10:00:00Z' }, auto: true })
    if (p.endsWith('/screenshots')) return json({ status: 'ok', error: '', shots: [], made_at: '2026-12-01T10:00:00Z' })
    if (/\/options\/a$/.test(p)) return json({ id: 'a', versions, building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0 })
    if (p.endsWith('/chat')) return json({ messages: [], paused: false })
    return route.fulfill({ status: 404, json: { detail: 'not stubbed' } })
  })
}

interface Offender { row: string; width: number; lines: number; why: string }

/** Sets each row (the parent of a text element) to every width and reports the ones that read badly. */
function measure(page: Page, textSel: string, groupSel: string, maxLines: number) {
  return page.evaluate(({ textSel, groupSel, maxLines, widths }) => {
    const bad: { row: string; width: number; lines: number; why: string }[] = []
    const texts = Array.from(document.querySelectorAll<HTMLElement>(`[data-testid="${textSel}"]`))
    for (const el of texts) {
      const row = el.parentElement as HTMLElement
      const lh = parseFloat(getComputedStyle(el).lineHeight)
      const label = (el.textContent ?? '').slice(0, 40)
      for (const w of widths) {
        row.style.width = `${w}px`
        const lines = Math.round(el.getBoundingClientRect().height / lh)
        const why: string[] = []
        if (lines < 1) why.push('not laid out')
        if (lines > maxLines) why.push(`${lines} lines`)
        if (row.scrollWidth > row.clientWidth) why.push('sideways overflow')
        const group = row.querySelector<HTMLElement>(`[data-testid="${groupSel}"]`)
        if (group && group.getBoundingClientRect().width > 0 && group.getBoundingClientRect().right > row.getBoundingClientRect().right + 0.5) why.push('group leaves the row')
        if (why.length) bad.push({ row: label, width: w, lines, why: why.join(', ') })
      }
      row.style.width = ''
    }
    return { count: texts.length, bad }
  }, { textSel, groupSel, maxLines, widths: WIDTHS })
}

const expectGood = (r: { count: number; bad: Offender[] }, min: number) => {
  expect(r.count, 'rows measured').toBeGreaterThanOrEqual(min)
  expect(r.bad).toEqual([])
}

const VIEWPORTS = [{ name: '390', width: 390, height: 844 }, { name: '1280', width: 1280, height: 860 }] as const
const APPROVE = `/design/${ISSUE}?step=approve`
const REFINE = `/design/${ISSUE}?step=refine`

test.describe('rows keep a readable text', () => {
  test.skip(({ isMobile }) => isMobile, 'it sets the viewport itself')

  for (const v of VIEWPORTS) {
    test.describe(`at ${v.name} px`, () => {
      test.beforeEach(async ({ page }) => { await page.setViewportSize({ width: v.width, height: v.height }) })

      test('the Changes card and the approve cards: a name takes at most 2 lines at every width', async ({ page }) => {
        await stub(page)
        await page.goto(rp(APPROVE))
        await expect(page.getByTestId('approve-card').first()).toBeVisible()
        await expect(page.getByTestId('badge-reopened').first()).toBeVisible()
        await expect(page.getByTestId('badge-noshot')).toHaveCount(1)
        expectGood(await measure(page, 'screen-name', 'screen-actions', 2), 19)
        expectGood(await measure(page, 'card-name', 'card-badges', 2), 19)
      })

      test('the text of a version: at most 2 lines at every width, also with Unpublish asked', async ({ page }) => {
        await stub(page)
        await page.goto(rp(REFINE))
        await expect(page.getByTestId('published-v1')).toContainText('Published')
        await expect(page.getByTestId('version-v2')).toContainText('Moved Save into the footer')
        expectGood(await measure(page, 'version-text', 'version-actions', 2), 4)
        await page.getByTestId('unpublish-v1').click()
        await expect(page.getByTestId('unpublish-confirm-v1')).toBeVisible()
        expectGood(await measure(page, 'version-text', 'version-actions', 2), 4)
      })

      test('one very long word breaks inside the row and causes no sideways scroll', async ({ page }) => {
        await stub(page, { long: LONG })
        await page.goto(rp(APPROVE))
        await expect(page.getByTestId('approve-card').first()).toBeVisible()
        const names = await measure(page, 'screen-name', 'screen-actions', 40)
        const cards = await measure(page, 'card-name', 'card-badges', 40)
        expect([...names.bad, ...cards.bad].filter((b) => b.why.includes('overflow') || b.why.includes('leaves'))).toEqual([])
        expect(await noHorizontalScroll(page), 'no sideways scroll on the approve step').toBe(true)
        await page.goto(rp(REFINE))
        await expect(page.getByTestId('version-v3')).toContainText(LONG.slice(0, 20))
        const versions = await measure(page, 'version-text', 'version-actions', 40)
        expect(versions.bad.filter((b) => b.why.includes('overflow') || b.why.includes('leaves'))).toEqual([])
        expect(await noHorizontalScroll(page), 'no sideways scroll on the refine step').toBe(true)
      })
    })
  }

  test('on a phone the row buttons keep 44 px', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await stub(page)
    await page.goto(rp(APPROVE))
    await expect(page.getByTestId('approve-card').first()).toBeVisible()
    for (const id of ['screen-approve', 'screen-reopen', 'card-approve', 'card-reopen']) {
      const boxes = await page.getByTestId(id).evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height))
      expect(boxes.length, id).toBeGreaterThan(0)
      for (const h of boxes) expect(h, id).toBeGreaterThanOrEqual(44)
    }
    await page.goto(rp(REFINE))
    await expect(page.getByTestId('restore-v1')).toBeVisible()
    for (const id of ['restore-v1', 'restore-v2', 'unpublish-v1']) {
      expect((await page.getByTestId(id).boundingBox())?.height ?? 0, id).toBeGreaterThanOrEqual(44)
    }
  })

  for (const vp of [{ name: 'phone', width: 360, height: 780 }, { name: 'foldable', width: 951, height: 669 }, { name: 'desktop', width: 1280, height: 860 }]) {
    for (const theme of ['light', 'dark'] as const) {
      test(`${vp.name} ${theme}: names read at a glance, no sideways scroll`, async ({ page }, testInfo) => {
        await page.setViewportSize({ width: vp.width, height: vp.height })
        await page.emulateMedia({ colorScheme: theme })
        await stub(page)
        await page.goto(rp(APPROVE))
        await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
        await expect(page.getByTestId('approve-card').first()).toBeVisible()
        expect(await noHorizontalScroll(page)).toBe(true)
        const lines = await page.evaluate(() => Array.from(document.querySelectorAll<HTMLElement>('[data-testid="screen-name"],[data-testid="card-name"]'))
          .map((el) => Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight))))
        expect(lines.length).toBeGreaterThan(0)
        expect(Math.max(...lines)).toBeLessThanOrEqual(2)
        await page.screenshot({ path: testInfo.outputPath(`approve-${vp.name}-${theme}.png`), fullPage: true })
        await page.goto(rp(REFINE))
        await expect(page.getByTestId('published-v1')).toBeVisible({ timeout: 20_000 })
        expect(await noHorizontalScroll(page)).toBe(true)
        await page.screenshot({ path: testInfo.outputPath(`refine-${vp.name}-${theme}.png`), fullPage: true })
      })
    }
  }
})
