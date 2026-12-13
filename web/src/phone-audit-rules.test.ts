import { describe, expect, it } from 'vitest'
import {
  checkTabBar, expectTabBar, failuresByArea, ignoredConsole, judge, slug, type Known, type Result, type RouteDef,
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
  const known: Known[] = [{ route: route.pattern, size: '360', theme: '*', rule: 'sideways-scroll', reason: 'board 674 px', ticket: 729 }]
  it('reports a known failure without failing', () => {
    const j = judge([result({ violations: [{ rule: 'sideways-scroll', detail: '674 > 360' }] })], known)
    expect(j.failures).toEqual([])
    expect(j.known).toHaveLength(1)
    expect(j.stale).toEqual([])
  })
  it('fails a new violation, naming page, size, theme and rule', () => {
    const j = judge([result({ size: '390', theme: 'dark', violations: [{ rule: 'touch-target', detail: 'button is 30 x 30 px' }] })], known)
    expect(j.failures).toEqual([`${route.pattern} | 390 | dark | touch-target: button is 30 x 30 px`])
  })
  it('fails a known entry that no longer happens (remove it), only for pages that were visited', () => {
    expect(judge([result()], known).stale[0]).toMatch(/no longer fails: remove it/)
    expect(judge([result({ size: '390' })], known).stale).toEqual([]) // 360 was not visited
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
