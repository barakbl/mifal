import { describe, expect, it } from 'vitest'
import { BUDGET_AT, BUDGET_NEAR, BUDGET_UNDER, FEW, FORTY, DONE_BY_CHALLENGER_CARD, APPLIED_OWNER_CARD } from './fixtures'
import { acceptLabel, BUTTON_HELP, BUTTONS, byColumn, COLUMN_CAPTION, costLabel, doneByChallenger, filterCounts, hasRunEvidence, headerNumbers, meterLevel, rankByCost, shownButtons, type ButtonKey } from './lib'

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

describe('the buttons of a card (#1281)', () => {
  it('every button name has a help text, and every help text names a button', () => {
    expect(Object.keys(BUTTON_HELP).sort()).toEqual(Object.keys(BUTTONS).sort())
    for (const k of Object.keys(BUTTONS) as ButtonKey[]) expect(BUTTON_HELP[k].trim().length).toBeGreaterThan(10)
  })
  it('an owner card without a proposal is answered with Agree, any other with Accept', () => {
    expect(acceptLabel({ proposal_kind: 'none', action: '', target: 'owner' })).toBe('Agree')
    expect(acceptLabel({ proposal_kind: 'none', action: '', target: 'run' })).toBe('Accept')
  })
  it('Look closer needs a run in the evidence', () => {
    expect(hasRunEvidence({ evidence: [{ type: 'note', ref: 'a/b', fact: '' }] })).toBe(false)
    expect(hasRunEvidence({ evidence: [{ type: 'run', ref: '7/1', fact: '' }] })).toBe(true)
  })
  it('lists only the buttons the card shows', () => {
    const base = { state: 'your_call' as const, proposal_kind: 'own_action' as const, action: 'queue_rewrite', target: 'brain' as const, evidence: [{ type: 'note', ref: 'a/b', fact: '' }], effect: null }
    expect(shownButtons(base)).toEqual(['do_it', 'dismiss'])
    expect(shownButtons({ ...base, evidence: [{ type: 'run', ref: '7/1', fact: '' }] })).toEqual(['do_it', 'dismiss', 'look_closer'])
    expect(shownButtons({ ...base, state: 'new' })).toEqual(['dismiss'])
    expect(shownButtons({ ...base, state: 'applied' })).toEqual(['undo'])
    expect(shownButtons({ ...base, state: 'closed' })).toEqual([])
    expect(shownButtons({ ...base, proposal_kind: 'none', action: '', target: 'owner' })).toEqual(['agree', 'dismiss'])
  })
})

describe('the board', () => {
  it('has a caption for each column', () => {
    expect(Object.values(COLUMN_CAPTION)).toEqual(['Not tested yet', 'Check running', 'Needs you', 'Following through', 'Last 30 days'])
  })
  it('counts the cards of each filter', () => {
    const c = filterCounts(FEW)
    expect(c.all).toBe(FEW.length)
    expect(c.brain + c.run + c.setup + c.owner).toBe(FEW.length)
  })
})
