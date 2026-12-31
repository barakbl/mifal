import { describe, expect, it } from 'vitest'
import { resultOf } from './fixtures'
import { barMode, chooseableIds, duration, fixCost, fixLabel, headline, newestFirst, openRemarks, summaryLine, ticketLook, usd } from './lib'

describe('usd', () => {
  it('keeps cents under ten dollars and rounds above', () => {
    expect([usd(58.2), usd(97.4), usd(4.2), usd(0.4), usd(null)]).toEqual(['$58', '$97', '$4.2', '$0.4', '—'])
  })
})

describe('duration', () => {
  it('says hours, minutes and days, and nothing when a stamp is missing', () => {
    expect(duration('2026-12-27T08:00:00Z', '2026-12-27T17:10:00Z')).toBe('9 hours')
    expect(duration('2026-12-27T08:00:00Z', '2026-12-27T08:40:00Z')).toBe('40 minutes')
    expect(duration('2026-12-20T08:00:00Z', '2026-12-27T08:00:00Z')).toBe('7 days')
    expect(duration(null, '2026-12-27T08:00:00Z')).toBe('')
  })
})

describe('summaryLine', () => {
  it('reads like the ticket: promises, tests, money, time', () => {
    expect(summaryLine(resultOf('everything_met'))).toBe('41 of 43 promises met, all tests green, $97 of $150, 9 hours')
    expect(summaryLine(resultOf('some_not_met'))).toBe('38 of 43 promises met, 1 test problem, 1 check not run, $97 of $150, 9 hours')
    const base = resultOf('everything_met')
    const prob = (id: string, state: 'not_met' | 'not_checked') => ({ id, kind: 'test', title: id, detail: '', state })
    expect(summaryLine({ ...base, reason: 'limit', problems: [] })).toContain('tests not checked')
    expect(summaryLine({ ...base, reason: 'no_progress', problems: [prob('test:none', 'not_checked')] })).toContain('tests not fully run')
    expect(summaryLine({ ...base, reason: 'rounds', problems: [{ ...prob('review:spec', 'not_met'), kind: 'review' }] })).toContain('all tests green, 1 other problem')
    const conflict = { id: 'conflict', kind: 'conflict', title: 'Conflict', detail: '', state: 'not_met' as const }
    const line = summaryLine({ ...base, reason: 'no_progress', problems: [conflict] })
    expect(line).toContain('tests not run, 1 other problem')
    expect(line).not.toContain('all tests green')
  })
})

describe('ticketLook', () => {
  it('has a state of its own for set aside', () => {
    expect(ticketLook({ state: 'set_aside', doing: '' }).label).toBe('Set aside')
    expect(ticketLook({ state: 'open', doing: 'running' }).label).toBe('Running')
    expect(ticketLook({ state: 'open', doing: 'merging' }).label).toBe('In the merge line')
    expect(ticketLook({ state: 'merged', doing: '' }).label).toBe('Merged')
    expect(ticketLook({ state: 'open', doing: 'in_lane' }).label).toBe('In a lane')
    expect(ticketLook({ state: 'closed', doing: 'in_lane' }).label).toBe('Closed')
  })
})

describe('newestFirst', () => {
  it('sorts by time and keeps the later row first when stamps are equal', () => {
    const e = (id: string, at: string) => ({ id, at, kind: 'gate' as const, text: id, ticket: null, usd: null })
    expect(newestFirst([e('a', '1'), e('b', '2'), e('c', '2')]).map((x) => x.id)).toEqual(['c', 'b', 'a'])
  })
})

describe('the choice', () => {
  it('lists only rows that can be chosen', () => {
    const ids = chooseableIds(resultOf('some_not_met'))
    expect(ids.has('promise:C7') && ids.has('person:C40') && ids.has('aside:1526') && ids.has('change:2')).toBe(true)
    expect(ids.has('review:spec')).toBe(false) // could not be checked: no button
  })
  it('the main button is Approve with nothing chosen and Fix otherwise', () => {
    expect([barMode(0, ''), barMode(0, '  '), barMode(1, ''), barMode(0, 'words')]).toEqual(['approve', 'approve', 'fix', 'fix'])
    expect([fixLabel(0), fixLabel(3)]).toEqual(['Fix', 'Fix 3 chosen'])
  })
})

describe('headline', () => {
  const ready = resultOf('ready_with_remarks')
  const notRun = (id: string) => ({ id, kind: 'not_checked', title: id, detail: '', state: 'not_checked' as const })
  it('all green, ready with a check that could not run, and a real stop', () => {
    expect(headline(resultOf('everything_met'))).toBe('Everything the gate checked is green.')
    expect(headline(ready)).toBe('Ready to merge. 1 check could not run.')
    expect(headline({ ...ready, problems: [notRun('a'), notRun('b')] })).toBe('Ready to merge. 2 checks could not run.')
    expect(headline(resultOf('some_not_met'))).toBe('It stopped: the last rounds fixed nothing more.')
    expect(headline(resultOf('limit'))).toBe('It stopped at the limit.')
  })
  it('is not ready when Approve is not possible, a promise is open or unchecked, there is no contract or an approval was given back', () => {
    const stop = 'It stopped: the last rounds fixed nothing more.'
    expect(headline({ ...ready, can_approve: false })).toBe(stop)
    expect(headline({ ...ready, promises: { ...ready.promises!, unchecked: 1 } })).toBe(stop)
    expect(headline({ ...ready, promises: { ...ready.promises!, met: 24 } })).toBe(stop)
    expect(headline({ ...ready, promises: null })).toBe(stop)
    expect(headline({ ...ready, promises: { ...ready.promises!, total: 0, met: 0, person: 0 } })).toBe(stop)
    expect(headline({ ...ready, problems: [{ ...notRun('approve:review') }] })).toBe(stop)
    expect(headline({ ...ready, problems: [{ ...notRun('t'), state: 'not_met' }] })).toBe(stop)
  })
})

describe('the cost of Fix and the open remarks', () => {
  it('says what the last check cost, without the parts that are not known', () => {
    expect(fixCost({ usd: 3.02, minutes: 6 })).toBe('Fix runs the final check again (last time: $3.02, 6 minutes).')
    expect(fixCost({ usd: null, minutes: 1 })).toBe('Fix runs the final check again (last time: 1 minute).')
    expect(fixCost(null)).toBe('Fix runs the final check again.')
  })
  it('counts the remarks', () => {
    expect([openRemarks(1), openRemarks(8)]).toEqual(['1 remark stays open.', '8 remarks stay open.'])
  })
  it('only a decision that is yours can be chosen, and every remark can', () => {
    const ids = chooseableIds(resultOf('ready_with_remarks'))
    expect(ids.has('decision:2') && ids.has('remark:00000001') && ids.has('remark:00000008')).toBe(true)
    expect(ids.has('decision:10')).toBe(false)
  })
})
