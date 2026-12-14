import { describe, expect, it } from 'vitest'
import type { TriageTicket, WorkflowSummary } from '@/lib/api/types'
import { HttpError } from '@/lib/api/client'
import { makeTicket } from './fixtures'
import { actionLabels, confidenceWord, groupByRepo, minutesLeft, numberList, otherBoards, parseFilters, percent, queueAfter, serializeFilters, suggestedOptions, ticketAge, ticketKey, toApiFilters, triageTicketPath, undoErrorCopy, validLabel, willSave } from './lib'

const board = (id: string, active: number | null = 1): WorkflowSummary => ({ meta: { id, name: id.toUpperCase(), active_version: active } }) as WorkflowSummary
const t = (number: number): TriageTicket => ({ number }) as TriageTicket

describe('suggestedOptions', () => {
  it('puts the suggestion first, keeps two runner-ups above 10% and drops the rest', () => {
    const o = suggestedOptions({
      board: 'a', reason: 'why', confidence: 0.92,
      runner_ups: [{ board: 'b', confidence: 0.4 }, { board: 'c', confidence: 0.2 }, { board: 'd', confidence: 0.15 }, { board: 'e', confidence: 0.05 }],
    })
    expect(o.map((x) => x.id)).toEqual(['a', 'b', 'c'])
    expect(o[0].reason).toBe('why')
  })
  it('drops a runner-up below the threshold even when there is room', () => {
    const o = suggestedOptions({ board: 'a', reason: '', confidence: 0.9, runner_ups: [{ board: 'b', confidence: 0.05 }] })
    expect(o.map((x) => x.id)).toEqual(['a'])
  })
  it('is empty without a suggestion', () => expect(suggestedOptions(null)).toEqual([]))
  it('lists the other active boards for the select', () => {
    const shown = suggestedOptions({ board: 'a', reason: '', confidence: 0.9, runner_ups: [] })
    expect(otherBoards([board('a'), board('b'), board('c', null)], shown).map((b) => b.meta.id)).toEqual(['b'])
  })
})

describe('confidence', () => {
  it('has a percentage and a word', () => {
    expect(percent(0.924)).toBe('92%')
    expect([0.9, 0.6, 0.2].map(confidenceWord)).toEqual(['High', 'Medium', 'Low'])
  })
})

describe('validLabel', () => {
  it('refuses empty and mifal: labels, trims the rest', () => {
    expect(validLabel('  ').ok).toBe(false)
    expect(validLabel('MIFAL:ready').ok).toBe(false)
    expect(validLabel(' bug ')).toEqual({ ok: true, label: 'bug' })
  })
})

describe('actionLabels', () => {
  it('has one label and tooltip per step', () => {
    const a = actionLabels('board', { accepting: true, isLast: false })
    expect(a.primary).toBe('Accept & save')
    expect(a.primaryTip).toBe('Save the suggested board with normal priority and no labels')
    expect(a.customise).toEqual({ label: 'Customise', tip: 'Set priority and labels before saving' })
    expect(actionLabels('board', { accepting: false, isLast: false }).primary).toBe('Save')
    expect(actionLabels('priority', { accepting: false, isLast: false }).primary).toBe('Next: labels')
    expect(actionLabels('labels', { accepting: false, isLast: false })).toMatchObject({ primary: 'Save & next', primaryTip: 'Save and open the next ticket', customise: null })
    expect(actionLabels('labels', { accepting: false, isLast: true }).primary).toBe('Save')
  })
})

describe('ticketAge / queue / summary', () => {
  const now = Date.parse('2026-12-08T12:00:00Z')
  it('ages', () => {
    expect(ticketAge('2026-12-08T11:59:30Z', now)).toBe('just arrived')
    expect(ticketAge('2026-12-08T11:30:00Z', now)).toBe('30 min old')
    expect(ticketAge('2026-12-08T09:00:00Z', now)).toBe('3 hours old')
    expect(ticketAge('2026-12-03T12:00:00Z', now)).toBe('5 days old')
  })
  it('queue after a ticket, narrowed by the passed queue', () => {
    const items = [t(1), t(2), t(3), t(4)]
    expect(queueAfter(items, 2).map((x) => x.number)).toEqual([3, 4])
    expect(queueAfter(items, 2, [1, 2, 4]).map((x) => x.number)).toEqual([4])
    expect(queueAfter(items, 9)).toEqual([])
  })
  it('will save', () => {
    expect(willSave('Checkout', { board: 'c', priority: 'high', labels: ['bug'] })).toBe('Will save: Checkout · high priority · bug')
    expect(willSave(null, { board: null, priority: 'normal', labels: [] })).toMatch(/Pick a board/)
  })
})

describe('filters', () => {
  it('round-trip through the URL and map to the API params', () => {
    const f = parseFilters(new URLSearchParams('repo=widgets&age=older-week'))
    expect(f).toEqual({ repo: 'widgets', age: 'older-week' })
    expect(serializeFilters(f).toString()).toBe('repo=widgets&age=older-week')
    expect(toApiFilters(f)).toEqual({ repo: 'widgets', min_age_days: 7 })
    expect(toApiFilters({ repo: null, age: 'day' })).toEqual({ max_age_days: 1 })
    expect(toApiFilters({ repo: null, age: 'any' })).toEqual({})
  })

  it('ignore an unknown age', () => {
    expect(parseFilters(new URLSearchParams('age=forever'))).toEqual({ repo: null, age: 'any' })
    expect(serializeFilters({ repo: null, age: 'any' }).toString()).toBe('')
  })
})

describe('groupByRepo', () => {
  it('groups the selected tickets with a suggestion by repo and leaves the rest out', () => {
    const items = [
      makeTicket({ repo: 'a', number: 1 }), makeTicket({ repo: 'b', number: 2 }), makeTicket({ repo: 'a', number: 3 }),
      makeTicket({ repo: 'a', number: 4, suggestion: null }), makeTicket({ repo: 'a', number: 5 }),
    ]
    const sel = new Set([ticketKey(items[0]), ticketKey(items[1]), ticketKey(items[2]), ticketKey(items[3])])
    expect([...groupByRepo(items, sel)]).toEqual([['a', [1, 3]], ['b', [2]]])
  })
})

describe('minutesLeft', () => {
  it('rounds up to whole minutes and stops at 0', () => {
    expect(minutesLeft(10 * 60_000, 0)).toBe(10)
    expect(minutesLeft(10 * 60_000, 1)).toBe(10)
    expect(minutesLeft(10 * 60_000, 9 * 60_000 + 1)).toBe(1)
    expect(minutesLeft(10 * 60_000, 10 * 60_000)).toBe(0)
    expect(minutesLeft(10 * 60_000, 11 * 60_000)).toBe(0)
  })
})

describe('triageTicketPath / undoErrorCopy', () => {
  it('builds the detail path and explains a refused undo', () => {
    expect(triageTicketPath('my repo', 7)).toBe('/triage/my%20repo/7')
    expect(undoErrorCopy(new HttpError(409, 'x', { reason: 'undo_expired' }))).toMatch(/window has passed/)
    expect(undoErrorCopy(new HttpError(409, 'x', { reason: 'moved_on' }))).toMatch(/moved on/)
    expect(undoErrorCopy(new HttpError(502, 'GitHub said no'))).toBe('GitHub said no')
  })
})

describe('numberList', () => {
  it('lists up to five numbers and counts the rest', () => {
    expect(numberList([1, 2, 3])).toBe('#1, #2, #3')
    expect(numberList([1, 2, 3, 4, 5])).toBe('#1, #2, #3, #4, #5')
    expect(numberList([1, 2, 3, 4, 5, 6, 7])).toBe('#1, #2, #3, #4, #5 +2 more')
  })
})
