import { describe, expect, it } from 'vitest'
import { BUDGET_AT, BUDGET_NEAR, BUDGET_UNDER, FEW, FORTY, DONE_BY_CHALLENGER_CARD, APPLIED_OWNER_CARD } from './fixtures'
import { acceptLabel, byColumn, costLabel, doneByChallenger, headerNumbers, meterLevel, rankByCost } from './lib'

describe('meterLevel', () => {
  it('is under, near from 80% of the cap and at the cap', () => {
    expect(meterLevel(BUDGET_UNDER)).toBe('under')
    expect(meterLevel(BUDGET_NEAR)).toBe('near')
    expect(meterLevel(BUDGET_AT)).toBe('at')
    expect(meterLevel({ cap_usd: 25, spent_usd: 20, blocked: null })).toBe('near')
    expect(meterLevel({ cap_usd: 25, spent_usd: 19.99, blocked: null })).toBe('under')
  })
  it('is at the cap when the server blocks paid work, or the cap is 0', () => {
    expect(meterLevel({ cap_usd: 25, spent_usd: 3, blocked: { reason: 'budget_cap', message: 'x' } })).toBe('at')
    expect(meterLevel({ cap_usd: 0, spent_usd: 0, blocked: null })).toBe('at')
  })
})

describe('cards', () => {
  it('puts every card in the column of its state', () => {
    const cols = byColumn(FORTY)
    expect(Object.values(cols).reduce((n, l) => n + l.length, 0)).toBe(40)
    expect(cols.your_call.every((c) => c.state === 'your_call')).toBe(true)
    expect(byColumn([]).closed).toEqual([])
  })
  it('ranks by cost today, unpriced cards last', () => {
    const ranked = rankByCost(FORTY)
    const priced = ranked.filter((c) => c.cost_amount != null && c.cost_unit.startsWith('$'))
    expect(ranked.slice(0, priced.length)).toEqual(priced)
    expect(priced.map((c) => c.cost_amount)).toEqual([...priced.map((c) => c.cost_amount)].sort((a, b) => (b ?? 0) - (a ?? 0)))
  })
  it('reads the cost as dollars for a money unit and as a count otherwise', () => {
    expect(costLabel({ cost_amount: 38.4, cost_unit: '$ a week' })).toBe('$38.40 a week')
    expect(costLabel({ cost_amount: 15, cost_unit: '$ a week' })).toBe('$15 a week')
    expect(costLabel({ cost_amount: 1, cost_unit: 'extra round in 4 runs' })).toBe('1 extra round in 4 runs')
    expect(costLabel({ cost_amount: null, cost_unit: '' })).toBe('not measured')
  })
  it('tells an own action from an applied ticket', () => {
    expect(doneByChallenger(DONE_BY_CHALLENGER_CARD)).toBe(true)
    expect(doneByChallenger(APPLIED_OWNER_CARD)).toBe(false)
  })
  it('counts open, waiting for you and proven this month', () => {
    expect(headerNumbers(FEW, new Date('2026-12-20T12:00:00Z'))).toEqual({ open: 6, waiting: 2, proven: 1 })
    expect(headerNumbers(FEW, new Date('2027-01-05T12:00:00Z')).proven).toBe(0)
  })
})

describe('acceptLabel', () => {
  it.each([
    [{ proposal_kind: 'ticket_draft' as const, action: '' }, 'Create ticket'],
    [{ proposal_kind: 'setting_change' as const, action: '' }, 'I changed it'],
    [{ proposal_kind: 'own_action' as const, action: 'queue_rewrite' }, 'Do it'],
    [{ proposal_kind: 'own_action' as const, action: '' }, null],
    [{ proposal_kind: 'none' as const, action: '' }, 'Accept'],
  ])('%j -> %s', (c, label) => {
    expect(acceptLabel(c)).toBe(label)
  })
})
