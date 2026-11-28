import { describe, expect, it } from 'vitest'
import type { FollowUp } from '@/lib/api/types'
import { activeFilterCount, compareRank, filterItems, filtersFromParams, filtersToParams, firstIds, groupByTicket, NO_FILTERS, optionsFor } from './grouping'

let n = 0
const mk = (over: Partial<FollowUp> = {}): FollowUp => ({
  id: ++n, summary: `item ${n}`, detail: '', reviewer: 'Code review', run_ticket: '7', run_seq: 1, step_id: '',
  status: 'pending', ticket_number: null, ticket_url: null, created_at: '2026-01-02T03:04:05Z',
  impact: null, effort: null, category: null, file: null, line: null, pr_number: null, workflow_id: null, ranked_by: null, group_ticket: null,
  ...over,
})

describe('compareRank', () => {
  it('orders by impact, then effort, then newest, with unranked last', () => {
    const none = mk()
    const lowS = mk({ impact: 'low', effort: 'S' })
    const highL = mk({ impact: 'high', effort: 'L' })
    const highS = mk({ impact: 'high', effort: 'S' })
    const highSNew = mk({ impact: 'high', effort: 'S', created_at: '2026-02-01T00:00:00Z' })
    expect([none, lowS, highL, highS, highSNew].sort(compareRank).map((i) => i.id)).toEqual([highSNew.id, highS.id, highL.id, lowS.id, none.id])
  })
})

describe('groupByTicket', () => {
  it('orders groups by their best item, runs newest first, and items by rank inside a run', () => {
    const a1 = mk({ run_ticket: '1', run_seq: 1, impact: 'low' })
    const b1 = mk({ run_ticket: '2', run_seq: 1, impact: 'medium', ticket_title: 'Second', pr_url: 'https://x/pull/2' })
    const b2 = mk({ run_ticket: '2', run_seq: 3, impact: 'high' })
    const b3 = mk({ run_ticket: '2', run_seq: 3, impact: 'medium' })
    const groups = groupByTicket([a1, b1, b2, b3])
    expect(groups.map((g) => g.ticket)).toEqual(['2', '1'])
    const g = groups[0]
    expect(g.count).toBe(3)
    expect(g.best.id).toBe(b2.id)
    expect(g.title).toBe('Second')
    expect(g.prUrl).toBe('https://x/pull/2')
    expect(g.runs.map((r) => r.seq)).toEqual([3, 1])
    expect(g.runs[0].items.map((i) => i.id)).toEqual([b2.id, b3.id])
  })

  it('previews only the first 3 items of a large group', () => {
    const items = [1, 2, 3, 4, 5].map((i) => mk({ run_ticket: '9', run_seq: (i % 2) + 1, impact: 'high', effort: 'S', created_at: `2026-01-0${i}T00:00:00Z` }))
    const [g] = groupByTicket(items)
    expect(firstIds(g, 3).size).toBe(3)
    expect(g.ids).toHaveLength(5)
  })
})

describe('filters', () => {
  const items = [
    mk({ impact: 'high', reviewer: 'Security', category: 'tests' }),
    mk({ impact: 'high', reviewer: 'Code review', category: 'naming' }),
    mk({ impact: 'low', reviewer: 'Code review', category: 'tests' }),
    mk(),
  ]
  it('is multi-select within a filter and AND across filters', () => {
    expect(filterItems(items, { ...NO_FILTERS, impact: ['high', 'low'] })).toHaveLength(3)
    expect(filterItems(items, { ...NO_FILTERS, impact: ['high', 'low'], category: ['tests'] })).toHaveLength(2)
    expect(filterItems(items, { ...NO_FILTERS, impact: ['unranked'] })).toHaveLength(1)
  })
  it('counts each option among the items that pass the other filters', () => {
    const f = { ...NO_FILTERS, category: ['tests'] }
    expect(optionsFor(items, f, 'impact')).toEqual([{ value: 'high', count: 1 }, { value: 'low', count: 1 }])
    expect(optionsFor(items, f, 'category')).toEqual([{ value: 'tests', count: 2 }, { value: 'naming', count: 1 }, { value: 'uncategorised', count: 1 }])
    expect(activeFilterCount(f)).toBe(1)
  })
  it('round-trips through the URL and drops unknown impacts', () => {
    const f = { impact: ['high', 'unranked'], reviewer: ['Code review'], category: ['tests', 'a11y'] }
    const p = filtersToParams(f, 'ranked', new URLSearchParams('other=1'))
    expect(p.get('other')).toBe('1')
    expect(p.get('view')).toBe('ranked')
    expect(filtersFromParams(new URLSearchParams(p.toString()))).toEqual(f)
    expect(filtersFromParams(new URLSearchParams('impact=huge')).impact).toEqual([])
  })
})
