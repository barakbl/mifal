import { describe, expect, it } from 'vitest'
import { mapNote } from '../testData'
import { healthCounts, matchesHealth } from './health'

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
})
