import { describe, expect, it } from 'vitest'
import { KINDS, applyFilters, parseFilters, serializeFilters, sortAttention, waitingLabel } from './lib'
import { itemsOfEveryKind, makeItem } from './fixtures'

describe('KINDS', () => {
  it('lists base_red right after merge_failed, like the sort groups', () => {
    expect(KINDS.indexOf('base_red')).toBe(KINDS.indexOf('merge_failed') + 1)
  })

  it('has the autonomous umbrella that is ready for the owner, next to the stuck one', () => {
    expect(KINDS.indexOf('umbrella_turn')).toBe(KINDS.indexOf('umbrella_stuck') + 1)
  })
})

describe('sortAttention', () => {
  it('puts what blocks a run first, then merges, failed runs, reviews, brain, production and setup', () => {
    const shuffled = [...itemsOfEveryKind()].reverse()
    expect(sortAttention(shuffled).map((i) => i.kind)).toEqual(['question', 'environment', 'merge_failed', 'run_failed', 'needs_review', 'brain', 'prod', 'setup'])
  })

  it('questions and environment problems are one group, the longest wait first', () => {
    const items = [
      makeItem({ id: 'a', kind: 'question', since: '2026-12-01T10:00:00Z' }),
      makeItem({ id: 'b', kind: 'environment', since: '2026-12-01T08:00:00Z' }),
      makeItem({ id: 'c', kind: 'question', since: '2026-12-01T09:00:00Z' }),
    ]
    expect(sortAttention(items).map((i) => i.id)).toEqual(['b', 'c', 'a'])
  })

  it('inside a group the oldest comes first, no start time last, then by id; the input is not changed', () => {
    const items = [
      makeItem({ id: 'z', since: null }),
      makeItem({ id: 'y', since: '2026-12-01T09:00:00Z' }),
      makeItem({ id: 'x', since: '2026-12-01T09:00:00Z' }),
      makeItem({ id: 'w', since: '2026-11-30T09:00:00Z' }),
    ]
    expect(sortAttention(items).map((i) => i.id)).toEqual(['w', 'x', 'y', 'z'])
    expect(items.map((i) => i.id)).toEqual(['z', 'y', 'x', 'w'])
  })
})

describe('waitingLabel', () => {
  const now = Date.parse('2026-12-01T12:00:00Z')
  it('says minutes, hours or days, and nothing without a start time', () => {
    expect(waitingLabel('2026-12-01T11:59:50Z', now)).toBe('waiting less than a minute')
    expect(waitingLabel('2026-12-01T11:48:00Z', now)).toBe('waiting 12 min')
    expect(waitingLabel('2026-12-01T09:00:00Z', now)).toBe('waiting 3 h')
    expect(waitingLabel('2026-11-28T12:00:00Z', now)).toBe('waiting 3 d')
    expect(waitingLabel(null, now)).toBeNull()
    expect(waitingLabel('not a date', now)).toBeNull()
  })
})

describe('filters', () => {
  it('round-trips through the URL and ignores unknown kinds', () => {
    const f = parseFilters(new URLSearchParams('repo=a&repo=b&kind=question&kind=bogus&kind=setup&repo=a'))
    expect(f).toEqual({ repos: ['a', 'b'], kinds: ['question', 'setup'] })
    expect(serializeFilters(f).toString()).toBe('repo=a&repo=b&kind=question&kind=setup')
    expect(serializeFilters({ repos: [], kinds: [] }).toString()).toBe('')
  })

  it('keeps items that match the repo and the kind (an empty filter keeps all)', () => {
    const items = [makeItem({ id: '1', repo: 'a', kind: 'question' }), makeItem({ id: '2', repo: 'b', kind: 'question' }), makeItem({ id: '3', repo: 'a', kind: 'setup' })]
    expect(applyFilters(items, { repos: [], kinds: [] })).toHaveLength(3)
    expect(applyFilters(items, { repos: ['a'], kinds: [] }).map((i) => i.id)).toEqual(['1', '3'])
    expect(applyFilters(items, { repos: ['a'], kinds: ['question'] }).map((i) => i.id)).toEqual(['1'])
  })
})
