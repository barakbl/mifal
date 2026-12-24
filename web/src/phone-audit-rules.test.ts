import { describe, expect, it } from 'vitest'
import {
  RULES, SIZES, checkTabBar, expectTabBar, failuresByArea, ignoredConsole, judge, opensAt, slug, type Known, type Result, type RouteDef,
} from '../e2e/phone-audit-rules'

// #735: jsdom cannot measure layout, so what is covered here is the logic around the measurements (the tab-bar rule,
// the console allowlist and the ratchet). The measurements themselves run in a real browser (phone-audit.spec.ts).
const route: RouteDef = { pattern: '/r/:repo/w/:workflow', url: '/r/alpha/w/default', area: 'board', tabBar: true, featureDirs: [] }
const result = (over: Partial<Result> = {}): Result => ({ route: route.pattern, url: route.url, area: 'board', size: '360', theme: 'light', violations: [], screenshot: 'x.png', ...over })

describe('tab bar rule', () => {
  it('expects the bar below md on pages that have it, never at 768', () => {
    expect(expectTabBar(route, 360)).toBe(true)
    expect(expectTabBar(route, 767)).toBe(true)
    expect(expectTabBar(route, 768)).toBe(false)
    expect(expectTabBar({ ...route, tabBar: false }, 360)).toBe(false)
  })
  it('fails a missing or hidden bar, and a bar on a page with its own chrome', () => {
    expect(checkTabBar(route, 360, { present: true, visible: true })).toEqual([])
    expect(checkTabBar(route, 360, { present: false, visible: false })[0].detail).toMatch(/missing/)
    expect(checkTabBar(route, 360, { present: true, visible: false })[0].detail).toMatch(/not visible/)
    expect(checkTabBar({ ...route, tabBar: false }, 360, { present: true, visible: true })).toHaveLength(1)
    expect(checkTabBar(route, 768, { present: false, visible: false })).toEqual([])
  })
})

describe('console allowlist', () => {
  it('ignores a cut-off stream and a deliberate 404, not a real error', () => {
    expect(ignoredConsole('Failed to load resource: net::ERR_ABORTED')).toBe(true)
    expect(ignoredConsole('Failed to load resource: the server responded with a status of 404 (Not Found)')).toBe(true)
    expect(ignoredConsole("Uncaught TypeError: Cannot read properties of undefined (reading 'map')")).toBe(false)
  })
})

describe('the ratchet', () => {
  const known: Known[] = [{ route: route.pattern, size: '360', theme: 'light', rule: 'sideways-scroll', count: 1, reason: 'board 674 px', ticket: 729 }]
  const sw = { rule: 'sideways-scroll' as const, detail: '674 > 360' }
  it('reports a known failure without failing', () => {
    const j = judge([result({ violations: [sw] })], known)
    expect(j.failures).toEqual([])
    expect(j.known).toHaveLength(1)
    expect(j.stale).toEqual([])
  })
  it('fails a new violation, naming page, size, theme and rule', () => {
    const j = judge([result({ size: '390', theme: 'dark', violations: [{ rule: 'touch-target', detail: 'button is 30 x 30 px' }] })], known)
    expect(j.failures).toEqual([`${route.pattern} | 390 | dark | touch-target: button is 30 x 30 px`])
  })
  it('fails a known rule on another size or theme, and one more violation than the count', () => {
    expect(judge([result({ size: '390', violations: [sw] })], known).failures).toHaveLength(1)
    expect(judge([result({ theme: 'dark', violations: [sw] })], known).failures).toHaveLength(1)
    const j = judge([result({ violations: [sw, { rule: 'sideways-scroll', detail: 'another' }] })], known)
    expect(j.known).toHaveLength(1)
    expect(j.failures).toEqual([expect.stringContaining('another (new: 2 violations, 1 known)')])
  })
  it('fails a known entry that no longer happens (remove it) or has fewer violations (lower it), only for visited cases', () => {
    expect(judge([result()], known).stale[0]).toMatch(/no longer fails: remove it/)
    const two = [{ ...known[0], count: 2 }]
    expect(judge([result({ violations: [sw] })], two).stale[0]).toMatch(/lower its count/)
    expect(judge([result({ size: '390' })], known).stale).toEqual([]) // 360 was not visited
    expect(judge([result({ theme: 'dark' })], known).stale).toEqual([])
    expect(judge([result({ route: '/other' })], known).stale).toEqual([])
  })
})

describe('report helpers', () => {
  it('counts violations per area and slugs routes', () => {
    expect(failuresByArea([result({ violations: [{ rule: 'load', detail: 'x' }] }), result({ area: 'run' })])).toEqual({ board: 1, run: 0 })
    expect(slug('/r/:repo/w/:workflow')).toBe('r-repo-w-workflow')
    expect(slug('/')).toBe('home')
  })
})

describe('sizes and engines (#1375)', () => {
  it('names the three iPhone Duo sizes, with touch, in WebKit; the old three stay in Chromium', () => {
    const by = Object.fromEntries(SIZES.map((x) => [x.name, x]))
    expect([by['iphone-closed'].width, by['iphone-closed'].height]).toEqual([466, 678])
    expect([by['iphone-open'].width, by['iphone-open'].height]).toEqual([951, 669])
    expect([by['iphone-open-portrait'].width, by['iphone-open-portrait'].height]).toEqual([669, 951])
    for (const n of ['iphone-closed', 'iphone-open', 'iphone-open-portrait']) {
      expect(by[n].engine).toBe('webkit')
      expect(by[n].touch).toBe(true)
      expect(by[n].iphone).toBe(true)
    }
    for (const n of ['360', '390', '768']) expect(by[n].engine).toBe('chromium')
  })
  it('knows the four layout rules, and the ratchet judges them like the others', () => {
    for (const r of ['off-center', 'overlap', 'popup-outside', 'safe-area'] as const) expect(RULES).toContain(r)
    const r = result({ size: 'iphone-open', violations: [{ rule: 'off-center', detail: 'span "Ready"' }] })
    expect(judge([r], []).failures).toHaveLength(1)
    const known: Known = { route: route.pattern, size: 'iphone-open', theme: 'light', rule: 'off-center', count: 1, reason: 'part 2', ticket: 1376 }
    expect(judge([r], [known]).failures).toEqual([])
  })
})

describe('open things (#1376)', () => {
  it('knows the two rules of the pass, and the ratchet judges them like the others', () => {
    expect(RULES).toContain('open-failed')
    expect(RULES).toContain('popup-off-center')
    const failed = { rule: 'open-failed' as const, detail: '[New ticket] [data-testid="x"] did not open: timeout' }
    expect(judge([result({ violations: [failed] })], []).failures).toEqual([`${route.pattern} | 360 | light | open-failed: ${failed.detail}`])
    const off = { rule: 'popup-off-center' as const, detail: 'the dialog is not in the middle' }
    expect(judge([result({ violations: [off] })], []).failures).toHaveLength(1)
  })
  it('applies an entry below or from a width, and at every width without either', () => {
    const open = { label: 'More', click: ['x'] }
    expect(opensAt(open, 360)).toBe(true)
    expect(opensAt({ ...open, below: 768 }, 767)).toBe(true)
    expect(opensAt({ ...open, below: 768 }, 768)).toBe(false)
    expect(opensAt({ ...open, from: 768 }, 767)).toBe(false)
    expect(opensAt({ ...open, from: 768 }, 951)).toBe(true)
    expect(opensAt({ ...open, from: 400, below: 700 }, 466)).toBe(true)
  })
})
