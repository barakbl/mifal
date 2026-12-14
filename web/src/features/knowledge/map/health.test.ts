import { describe, expect, it } from 'vitest'
import { brainMap, mapNote } from '../testData'
import { NO_FILTERS, healthCounts, healthMap, matchesHealth, passes } from './health'

const hub = mapNote({ id: 'hub', is_hub: true, cluster: 'hub', health: ['stale'] })
const a = mapNote({ id: 'a', health: ['stale', 'broken'] })
const b = mapNote({ id: 'b', health: ['never', 'new'] })
const c = mapNote({ id: 'c', health: [] })

describe('health', () => {
  it('counts every flag and leaves the hub out', () => {
    expect(healthCounts([hub, a, b, c])).toEqual({ stale: 1, pending: 0, broken: 1, never: 1, new: 1 })
  })

  it('matches a note with any of the chosen flags, and everything with none chosen', () => {
    expect(matchesHealth(c, new Set())).toBe(true)
    expect(matchesHealth(a, new Set(['broken']))).toBe(true)
    expect(matchesHealth(b, new Set(['stale', 'never']))).toBe(true)
    expect(matchesHealth(c, new Set(['stale']))).toBe(false)
    expect(matchesHealth(hub, new Set(['never']))).toBe(true)
  })

  it('treats a note without flags (an older server) as healthy', () => {
    const old = { ...c, health: undefined } as unknown as typeof c
    expect(healthCounts([old]).stale).toBe(0)
    expect(matchesHealth(old, new Set(['stale']))).toBe(false)
  })

  it('turns the flags into booleans per note', () => {
    const h = healthMap(brainMap([a, b, c]))
    expect(h.get('a')).toEqual({ stale: true, pending: false, broken: true, never: false, new: false })
    expect(h.get('b')?.never).toBe(true)
    expect(h.get('c')).toEqual({ stale: false, pending: false, broken: false, never: false, new: false })
  })
})

describe('passes', () => {
  const n = mapNote({ id: 'a', cluster: 'gotcha', repos: ['acme/widgets'] })
  const h = { stale: false, pending: false, broken: false, never: true, new: false }

  it('lets everything through with no filters', () => expect(passes(n, h, NO_FILTERS)).toBe(true))
  it('is "any of" within health and "and" between groups', () => {
    expect(passes(n, h, { ...NO_FILTERS, health: new Set(['stale', 'never']) })).toBe(true)
    expect(passes(n, h, { ...NO_FILTERS, health: new Set(['stale']) })).toBe(false)
    expect(passes(n, h, { ...NO_FILTERS, health: new Set(['never']), types: new Set(['decision']) })).toBe(false)
    expect(passes(n, h, { ...NO_FILTERS, repos: new Set(['acme/widgets']) })).toBe(true)
    expect(passes(n, h, { ...NO_FILTERS, repos: new Set(['other/x']) })).toBe(false)
  })
})
