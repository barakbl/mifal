import { describe, expect, it } from 'vitest'
import { MANY } from './fixtures'
import { labDetail, labItem } from './fixtures'
import { canRaiseBudget, chipOf, comparisonLine, costLine, estimateLine, estimateSideLine, formatLabDate, groupExperiments, looksLine, minDifferenceLine, missingWords, needsOwner, pauseSentence, sameOnBothLine, selfCheckName, sideName, startLine, statusLine, verdictName } from './lib'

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

  it('puts a counted Explore under Ended: it has no verdict, so it waits for no decision (#1464)', () => {
    const items = [labItem({ id: 1, state: 'counted', mode: 'explore', verdict: null }), labItem({ id: 2, state: 'counted', mode: 'trial', verdict: 'clear' })]
    expect(groupExperiments(items).map((g) => [g.key, g.items.map((e) => e.id)])).toEqual([['waits', [2]], ['ended', [1]]])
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
    [{ state: 'paused', pause_code: 'error' }, 'Paused', 'dashed'],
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
    // lower is better: the server says the side, as a negative difference is B
    expect(verdictName('leaning', { mean_difference: -0.4, leans: 'b' })).toBe('Leaning to B')
    expect(verdictName('leaning', { mean_difference: 0.4, leans: 'a' })).toBe('Leaning to A')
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

describe('the plan in plain words (#1419)', () => {
  const sides = (a: [string, string], b: [string, string]) => ({ a: { model: a[0], effort: a[1] }, b: { model: b[0], effort: b[1] } })
  const OPUS = 'claude-opus-5-6'

  it('names a side by the field of the change', () => {
    const effort = { field: 'planner_effort', a: 'medium', b: 'xhigh' }
    expect(sideName(effort, sides([OPUS, 'medium'], [OPUS, 'xhigh']), 'b')).toBe('Extra high effort')
    expect(sideName({ field: 'planner_model', a: 'sonnet', b: 'opus' }, sides(['claude-sonnet-5-6', 'high'], [OPUS, 'high']), 'b')).toBe('Opus 5.6')
    expect(sideName({ field: 'planner_model_effort', a: {}, b: {} }, sides(['claude-sonnet-5-6', 'low'], [OPUS, 'high']), 'b')).toBe('Opus 5.6, high effort')
    expect(sideName(effort, null, 'a')).toBe('Medium effort') // without the server's sides, from the plan
    expect(sideName(null, null, 'a')).toBe('')
  })

  it('says B against A, and two equal sides for a self-check', () => {
    const change = { field: 'planner_effort', a: 'medium', b: 'high' }
    expect(comparisonLine({ change, sides: sides([OPUS, 'medium'], [OPUS, 'high']), self_check: '' })).toBe('High effort against medium effort')
    expect(comparisonLine({ change: null, sides: null, self_check: '' })).toBe('')
    expect(comparisonLine({ change, sides: sides([OPUS, 'medium'], [OPUS, 'medium']), self_check: 'same_against_same' })).toBe('Two equal sides, medium effort')
  })

  it('names the held setting only when the sides have it equal', () => {
    const effort = { field: 'planner_effort', a: 'medium', b: 'high' }
    expect(sameOnBothLine(effort, sides([OPUS, 'medium'], [OPUS, 'high']))).toBe('The same on both sides: the Planner, Opus 5.6, the tickets and the code they start from.')
    expect(sameOnBothLine(effort, sides([OPUS, 'medium'], ['claude-sonnet-5-6', 'high']))).toBe('The same on both sides: the Planner, the tickets and the code they start from.')
    expect(sameOnBothLine(effort, null)).toBe('The same on both sides: the Planner, the tickets and the code they start from.')
    expect(sameOnBothLine({ field: 'planner_model', a: 'x', b: 'y' }, sides(['a', 'high'], ['b', 'high']))).toContain('the Planner, high effort, the tickets')
  })

  it('lists the looks and the end of the plan once each', () => {
    expect(looksLine([10, 20], 24)).toBe('After 10, 20 and 24 tickets')
    expect(looksLine([12, 24], 24)).toBe('After 12 and 24 tickets')
    expect(looksLine([], 20)).toBe('After 20 tickets')
    expect(looksLine([], null)).toBe('')
  })

  it('shows the raw value of a change it does not know, from the sides or from the plan (#1460)', () => {
    const change = { field: 'plan_turns', a: 10, b: 20 }
    const sides = { a: { model: OPUS, effort: 'high', max_turns: 10 }, b: { model: OPUS, effort: 'high', max_turns: 20 } }
    expect(sideName(change, sides, 'b')).toBe('max turns 20')
    expect(sideName(change, null, 'a')).toBe('10')
    expect(sideName({ field: 'plan_flag', a: true, b: false }, null, 'b')).toBe('false')
  })

  it('writes the smallest difference in the unit of a measure that is not a fraction', () => {
    expect(minDifferenceLine(0.5, 'plan_minutes', 'minutes')).toBe('0.5 minutes')
    expect(minDifferenceLine(0.05, 'file_match', 'fraction')).toBe('5 points of file match')
  })

  it('writes the smallest difference in points, one decimal at most', () => {
    expect(minDifferenceLine(0.05, 'file_match')).toBe('5 points of file match')
    expect(minDifferenceLine(0.123, 'file_match')).toBe('12.3 points of file match')
    expect(minDifferenceLine(0.01, 'file_match')).toBe('1 point of file match')
    expect(minDifferenceLine(null, 'file_match')).toBe('')
  })

  it('says where each side of the estimate comes from', () => {
    expect(estimateSideLine('A', { basis: 'history', usd: 0.51, minutes: 4, samples: 34 })).toBe('A: $0.51 a plan, from 34 earlier plans with this model')
    expect(estimateSideLine('B', { basis: 'price_ratio', usd: 0.2, minutes: 4, samples: 2 })).toBe('B: $0.20 a plan, too few earlier plans, so worked out from the price of the model')
    expect(estimateSideLine('A', { basis: 'none', usd: null, minutes: null, samples: 0 })).toBe('A: no earlier plans to go on')
    const sides2 = { a: { basis: 'none', usd: null, minutes: null, samples: 0 }, b: { basis: 'none', usd: null, minutes: null, samples: 0 } } as const
    expect(estimateLine({ usd: 19.92, hours: 3.5, sides: sides2, text: 'x' })).toBe('About $19.92 and 3.5 hours')
    expect(estimateLine({ usd: null, hours: null, sides: sides2, text: 'no estimate: no earlier plans' })).toBe('no estimate: no earlier plans')
  })

  it('puts the missing keys in plain words', () => {
    expect(missingWords(['question'])).toBe('the question')
    expect(missingWords(['change', 'tickets', 'budget_usd'])).toBe('the one change, the number of tickets and the most it may spend')
    expect(missingWords([])).toBe('')
  })

  it('says when it starts: after the experiment that runs now, else by itself', () => {
    expect(startLine(MANY.items, 67)).toBe('It starts after experiment 66 ends.')
    expect(startLine(MANY.items, 66)).toBe('It starts by itself when no ticket needs Claude.')
    expect(startLine(undefined, 1)).toBe('It starts by itself when no ticket needs Claude.')
  })
})

describe('pauseSentence (R46): each reason of the gate has its own plain sentence', () => {
  const paused = (code: Parameters<typeof labDetail>[0]['pause_code'], reason: string, over: Parameters<typeof labDetail>[0] extends infer T ? Partial<T> : never = {}) =>
    labDetail({ id: 14, state: 'paused', replicates: null, pause_code: code, pause_reason: reason, budget_usd: 36, budget: { limit_usd: 36, spent_usd: 30.1, held_usd: 3, left_usd: 2.9 }, ...over })
  const NO_ACTION = /do not have to do anything|nothing to do/i

  it('usage limit: the server words, then that it goes on by itself', () => {
    expect(pauseSentence(paused('usage_limit', 'the Claude usage limit is in effect until 17:00'))).toBe('The Claude usage limit is in effect until 17:00. The experiment goes on by itself after that.')
  })

  it('ticket: the owner\'s tickets go first', () => {
    expect(pauseSentence(paused('ticket', 'ticket #12 is running'))).toBe('Ticket #12 is running. Your tickets go first, and the experiment goes on by itself after that.')
  })

  it("hours: it goes on when the Lab's hours start", () => {
    expect(pauseSentence(paused('hours', "it is outside the Lab's hours (22:00-06:00)"))).toBe("It is outside the Lab's hours (22:00-06:00). It goes on by itself when they start.")
  })

  it('another experiment: one at a time', () => {
    expect(pauseSentence(paused('experiment', 'experiment 12 was approved first and has the Lab'))).toBe('Experiment 12 was approved first and has the Lab. Only one experiment runs at a time, so this one goes on when the Lab is free.')
  })

  it('budget: this experiment\'s own budget, the figures, the way out, and no command and no daily budget', () => {
    const text = pauseSentence(paused('budget', 'the budget is not enough (mifal lab new --replicates 3)', { jobs: { items: [{ status: 'done', max_usd: 1 }, { status: 'open', max_usd: 5.5 }] } }))
    expect(text).toBe("This experiment's own budget is not enough: $33.10 of $36.00 is used, and the next plan may cost up to $5.50. Stop it, or make a new version with a larger budget. A new version starts from the beginning.")
    expect(text).not.toMatch(/mifal lab|daily|do not have to do anything/i)
  })

  it('budget: drops the clause for the next plan when no job is open, and says replication for a replication', () => {
    const text = pauseSentence(paused('budget', 'x', { replicates: 3 }))
    expect(text).toContain('$33.10 of $36.00 is used.')
    expect(text).toContain('make a new replication with a larger budget')
  })

  it('budget at the maximum: it can only be stopped', () => {
    const e = paused('budget', 'x', { budget_usd: 100 })
    expect(canRaiseBudget(e)).toBe(false)
    expect(pauseSentence(e)).toContain('already at the most there is, $100.00, so it can only be stopped.')
    expect(pauseSentence(e)).not.toMatch(/new version/)
  })

  it('no runner: says this version of mifal cannot run it, and that the owner updates mifal or stops it', () => {
    const text = pauseSentence(paused('no_runner', 'no runner exists for a trial on the planner step'))
    expect(text).toBe('This version of mifal has no way to run it. Update mifal, or stop the experiment.')
    expect(text).not.toMatch(NO_ACTION)
  })

  it('error: gives the reason, says mifal tries again by itself and that the owner may stop it', () => {
    const text = pauseSentence(paused('error', '3 tries in a row failed: disk is full'))
    expect(text).toBe('3 tries in a row failed: disk is full. mifal tries again every few minutes and goes on by itself when the error is gone. Stop it if it stays.')
    expect(statusLine(labItem({ id: 1, state: 'paused', pause_code: 'error' }))).toBe('Paused after an error')
  })

  it('an unknown code shows the server\'s words, and a running experiment has no sentence', () => {
    expect(pauseSentence(paused('' as never, 'something new'))).toBe('Something new.')
    expect(pauseSentence(labDetail({ id: 1, state: 'running', pause_code: '', pause_reason: '' }))).toBe('')
  })

  it('only the budget, a missing runner and an error need the owner', () => {
    expect(['usage_limit', 'ticket', 'hours', 'experiment', 'budget', 'no_runner', 'error'].map((c) => needsOwner(c as never))).toEqual([false, false, false, false, true, true, true])
  })
})
