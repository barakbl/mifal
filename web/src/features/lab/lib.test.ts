import { describe, expect, it } from 'vitest'
import { MANY } from './fixtures'
import { labItem } from './fixtures'
import { chipOf, costLine, formatLabDate, groupExperiments, selfCheckName, statusLine, verdictName } from './lib'

describe('groupExperiments', () => {
  it('makes the four groups of the design with their counts, waiting ones before counted ones', () => {
    const groups = groupExperiments(MANY.items)
    expect(groups.map((g) => [g.title, g.items.length])).toEqual([['Waits for you', 2], ['Running now', 1], ['Drafts', 2], ['Ended', 64]])
    expect(groups[0].items.map((e) => [e.id, e.state])).toEqual([[67, 'waiting'], [65, 'counted']])
  })

  it('leaves out an empty group and puts a counted self-check, a decided and a stopped one under Ended', () => {
    const items = [
      labItem({ id: 1, state: 'counted', self_check: 'same_against_same', verdict: 'no_difference_seen' }),
      labItem({ id: 2, state: 'decided' }),
      labItem({ id: 3, state: 'stopped' }),
      labItem({ id: 4, state: 'paused', pause_code: 'ticket' }),
    ]
    expect(groupExperiments(items).map((g) => [g.key, g.items.map((e) => e.id)])).toEqual([['running', [4]], ['ended', [3, 2, 1]]])
    expect(groupExperiments([])).toEqual([])
  })

  it('orders a group by newest update, then by number', () => {
    const items = [
      labItem({ id: 1, state: 'draft', updated: '2026-12-01T10:00:00+00:00' }),
      labItem({ id: 2, state: 'draft', updated: '2026-12-03T10:00:00+00:00' }),
      labItem({ id: 3, state: 'draft', updated: '2026-12-03T10:00:00+00:00' }),
    ]
    expect(groupExperiments(items)[0].items.map((e) => e.id)).toEqual([3, 2, 1])
  })
})

describe('chipOf', () => {
  it.each([
    [{ state: 'waiting' }, 'Waits for you', 'solid'],
    [{ state: 'running' }, 'Running', 'tint'],
    [{ state: 'draft' }, 'Draft', 'dashed'],
    [{ state: 'paused', pause_code: 'ticket' }, 'On hold', 'dashed'],
    [{ state: 'paused', pause_code: 'budget' }, 'Paused', 'dashed'],
    [{ state: 'paused', pause_code: 'no_runner' }, 'Paused', 'dashed'],
    [{ state: 'counted' }, 'Ended', 'plain'],
    [{ state: 'decided' }, 'Decided', 'plain'],
    [{ state: 'stopped' }, 'Stopped', 'plain'],
  ] as const)('%j is %s, %s', (over, label, kind) => {
    expect(chipOf(labItem({ id: 1, ...over }))).toEqual({ label, kind })
  })
})

describe('statusLine and costLine', () => {
  const at = (id: number) => MANY.items.find((e) => e.id === id)!
  it('says what the experiment does, in the design\'s words', () => {
    expect(statusLine(at(69))).toBe('Draft')
    expect(statusLine(at(67))).toBe('Needs your approval')
    expect(statusLine(at(66))).toBe('7 of 20 tickets done')
    expect(statusLine(at(65))).toBe('Clear difference. Needs your decision')
    expect(statusLine(at(64))).toBe('Leaning to B')
    expect(statusLine(at(63))).toBe('Stopped, no verdict')
    expect(statusLine(at(58))).toBe('Self-check passed')
  })

  it('says Running without progress, and why a paused one waits', () => {
    expect(statusLine(labItem({ id: 1, state: 'running' }))).toBe('Running')
    expect(statusLine(labItem({ id: 1, state: 'paused', pause_code: 'usage_limit' }))).toBe('Waiting for the usage limit')
    expect(statusLine(labItem({ id: 1, state: 'paused', pause_code: 'budget' }))).toBe('Paused, the budget is not enough')
    expect(statusLine(labItem({ id: 1, state: 'paused', pause_code: 'no_runner' }))).toBe('Paused, mifal cannot run this kind of experiment yet')
    expect(statusLine(labItem({ id: 1, state: 'paused', pause_code: '', pause_reason: 'something new' }))).toBe('something new')
  })

  it('shows cost as a limit before it runs and against the budget after', () => {
    expect(costLine(at(67))).toBe('up to $26.00')
    expect(costLine(at(69))).toBe('no limit set yet')
    expect(costLine(at(66))).toBe('$10.72 of $36.00')
    expect(costLine(at(65))).toBe('$9.84 of $14.00')
  })
})

describe('verdictName and selfCheckName', () => {
  it('names the five verdicts; leaning reads the sign the server gave and never a number of its own', () => {
    expect(verdictName('clear', null)).toBe('Clear difference')
    expect(verdictName('no_difference_seen', null)).toBe('No difference seen')
    expect(verdictName('worse', null)).toBe('B is worse')
    expect(verdictName('not_proven', null)).toBe('Not proven')
    expect(verdictName('leaning', { mean_difference: 0.045 })).toBe('Leaning to B')
    expect(verdictName('leaning', { mean_difference: -0.02 })).toBe('Leaning to A')
    expect(verdictName('leaning', null)).toBe('Leaning')
  })

  it('a self-check passes only with no difference', () => {
    expect(selfCheckName('no_difference_seen')).toBe('Self-check passed')
    expect(selfCheckName('clear')).toBe('Self-check failed')
    expect(selfCheckName('worse')).toBe('Self-check failed')
    expect(selfCheckName('leaning')).toBe('Self-check not proven')
    expect(selfCheckName('not_proven')).toBe('Self-check not proven')
  })
})

describe('formatLabDate', () => {
  it('reads the date in UTC, the same everywhere', () => {
    expect(formatLabDate('2026-12-23T23:30:00+00:00')).toBe('23 Dec 2026')
    expect(formatLabDate('2026-09-01T00:00:00+00:00')).toBe('1 Sep 2026')
    expect(formatLabDate('nope')).toBe('')
  })
})
