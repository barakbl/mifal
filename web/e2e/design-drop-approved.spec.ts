// #1413: approving a screen never drops a change the owner did not see in a list. The studio API is stubbed: a screen with
// a change the owner approved (not applied yet) and one from the UI reviewer. Desktop and a 360 px phone.
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const ISSUE = 1413
const MD = '# Board\n<!-- has-ui: true -->\n\n## Goals\n- Find a ticket fast\n\n## Screens\n- **Board**: the list\n  - Empty\n'
const version = { id: 'v1', kind: 'build', from_version: null, job: 'j1', cost_usd: 1.2, summary: '', unreached: [], shots_checked: true, created_at: '2026-12-01T10:00:00Z' }
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const pin = (id: string, text: string, source: string, status: string) => ({ id, selector: '#main', rx: 0.5, ry: 0.5, text, status, reason: '', created_at: '', source, screen: 'Board' })
const PINS = [pin('p1', 'Use the real rule names', 'you', 'approved'), pin('p2', 'Tighten the spacing', 'ui', 'proposed')]
const screens = (state: 'open' | 'approved') => [{
  screen: 'Board', status: state === 'approved' ? 'approved' : 'has open items', reason: '', version: 'v1', open_items: state === 'approved' ? 0 : 2, approved_items: state === 'approved' ? 0 : 1,
  states: [{ state: 'default', file: 'b.png', reached: true, override: '' }],
}]

async function stub(page: Page, bodies: { approve: unknown[]; undo: unknown[] }) {
  let state: 'open' | 'approved' = 'open'
  await page.route(/\/screenshots\//, (route) => route.fulfill({ contentType: 'image/png', body: PNG }))
  await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), (route) => {
    const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
    const json = (body: unknown) => route.fulfill({ json: body })
    const dropped = () => (state === 'approved' ? { batch: 'b1', count: 2, screens: ['Board'] } : null)
    if (route.request().method() === 'POST') {
      if (p.endsWith('/screens/approve')) { bodies.approve.push(route.request().postDataJSON()); state = 'approved'; return json({ screens: screens(state), version: 'v1', dropped: dropped() }) }
      if (p.endsWith('/screens/undo-drop')) { bodies.undo.push(route.request().postDataJSON()); state = 'open'; return json({ screens: screens(state), version: 'v1', dropped: null }) }
      return route.fulfill({ status: 405, json: { detail: 'stubbed' } })
    }
    if (p === '') return json({ ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Board', body: '', budget_usd: 5, spent_usd: 1, remaining_usd: 4, paused: false, jobs: [], options: [{ id: 'a', versions: ['v1'] }] })
    if (p === '/brief') return json({ markdown: MD, has_ui: true, approved: true, comment_url: null, demos_exist: true })
    if (p === '/options') return json({ rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Chips', direction: 'Chips', round: 1 }] }], current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5 })
    if (p.endsWith('/screens')) return json({ screens: screens(state), version: 'v1', dropped: dropped() })
    if (p.endsWith('/finish-gate')) return json({ can_finish: false, review_version: 'v1', blockers: [], carried: 0, open_questions: 0, unapproved: [], missing_shots: [] })
    if (p.endsWith('/pins')) return json(state === 'approved' ? PINS.map((x) => ({ ...x, status: 'rejected', reason: 'approved as is' })) : PINS)
    if (/\/options\/a$/.test(p)) return json({ id: 'a', versions: [version], building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 1 })
    if (p.endsWith('/chat')) return json({ messages: [], paused: false })
    return route.fulfill({ status: 404, json: { detail: 'not stubbed' } })
  })
}

test.describe('approve a screen with open changes', () => {
  test.skip(({ isMobile }) => isMobile, 'it sets the viewport itself')
  for (const vp of [{ name: 'desktop', width: 1280, height: 800 }, { name: 'phone', width: 360, height: 740 }]) {
    test(`on ${vp.name}: Apply first, the full list, drop, then Undo`, async ({ page }) => {
      const bodies = { approve: [] as unknown[], undo: [] as unknown[] }
      await stub(page, bodies)
      await page.setViewportSize({ width: vp.width, height: vp.height })
      await page.goto(rp(`/design/${ISSUE}?step=approve`))
      await expect(page.getByTestId('apply-first')).toContainText('1 change you approved is not in the demo yet. Apply it first.')
      await expect(page.getByTestId('card-tick')).toBeDisabled()
      await page.getByTestId('card-approve-anyway').click()
      const dialog = page.getByTestId('drop-dialog')
      await expect(dialog).toBeVisible()
      await expect(page.getByTestId('drop-change')).toHaveText([/Use the real rule names/, /Tighten the spacing/])
      await expect(page.getByTestId('drop-source').first()).toHaveText('Asked by You')
      await expect(page.getByTestId('drop-approved')).toHaveCount(1)
      await expect(page.getByTestId('drop-carry')).toBeVisible()
      expect(await noHorizontalScroll(page)).toBe(true)
      await page.getByTestId('drop-confirm').click()
      await expect.poll(() => bodies.approve).toEqual([{ screen: 'Board', drop: ['p1', 'p2'], batch: expect.any(String) }])
      await expect(page.getByTestId('dropped-line')).toContainText('2 changes were dropped')
      await page.getByTestId('dropped-undo').click()
      await expect.poll(() => bodies.undo).toEqual([{ batch: 'b1' }])
      await expect(page.getByTestId('dropped-line')).toHaveCount(0)
    })
  }
})
