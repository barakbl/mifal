import { describe, expect, it } from 'vitest'
import { resultOf } from './fixtures'
import { barMode, chooseableIds, duration, fixLabel, newestFirst, summaryLine, ticketLook, usd } from './lib'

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
