import { beforeEach, describe, expect, it } from 'vitest'
import { friendlyModel, OPUS, SONNET } from '@/lib/models'
import { labDetail } from './fixtures'
import {
  blank, BUDGET_ERROR, BUDGET_HINT, check, dropKept, firstBad, fromDraft, keptKey, readKept, sidesFor, stepsOf, summary, TICKETS_ERROR, TICKETS_HINT, toBody, writeKept,
  type WizardForm,
} from './wizardRules'

const filled = (over: Partial<WizardForm> = {}): WizardForm => ({
  ...blank(), question: 'Does low effort plan small tickets as well as medium effort?', h1: 'Low effort names the right files as often.', a: 'medium', b: 'low',
  tickets: '20', budget_usd: '15', ...over,
})
const size = (tickets: string, budget_usd: string) => check('size', filled({ tickets, budget_usd }))

describe('the limits of the size step (server/src/mifal/lab.py)', () => {
  it.each([['9', false], ['10', true], ['60', true], ['61', false], ['10.5', false], ['', false], ['abc', false], [' 20 ', true]])('%j tickets: ok is %s', (tickets, ok) => {
    const x = size(tickets, '15')
    expect(x.tickets === undefined).toBe(ok)
    if (!ok) expect(x.tickets).toBe('Enter a whole number from 10 to 60.')
  })

  it.each([['0', false], ['0.01', true], ['100', true], ['100.01', false], ['', false], ['-5', false], ['1e1', false]])('$%s budget: ok is %s', (budget, ok) => {
    const x = size('20', budget)
    expect(x.budget_usd === undefined).toBe(ok)
    if (!ok) expect(x.budget_usd).toBe('Enter an amount above $0 and at most $100.')
  })

  it('names the limits in the hints and the error texts', () => {
    expect(TICKETS_HINT).toContain('From 10 to 60')
    expect(TICKETS_ERROR).toContain('from 10 to 60')
    expect(BUDGET_HINT).toBe('At most $100. mifal stops before it goes over this.')
    expect(BUDGET_ERROR).toContain('above $0 and at most $100')
  })
})

describe('the other checks', () => {
  it('asks for a question that ends with a question mark, only for a Trial', () => {
    expect(check('kind', filled({ question: '  ' })).question).toBe('Write the question in one sentence.')
    expect(check('kind', filled({ question: 'Is low effort enough.' })).question).toBe('End the question with a question mark.')
    expect(check('kind', filled())).toEqual({})
    expect(check('kind', filled({ kind: 'self_check', question: '' }))).toEqual({})
  })

  it('refuses two equal sides and the expectation steps without text or points', () => {
    expect(Object.keys(check('sides', filled({ a: 'low', b: 'low' })))).toEqual(['b'])
    expect(Object.keys(check('expect', filled({ h1: '', h0: ' ', min_difference: '0' }))).sort()).toEqual(['h0', 'h1', 'min_difference'])
    expect(check('expect', filled({ min_difference: '51' })).min_difference).toBe('Enter a number from 1 to 50.')
    expect(check('expect', filled({ min_difference: '50' }))).toEqual({})
  })

  it('finds the first step with a problem; a self-check has three steps', () => {
    expect(firstBad(filled())).toBeNull()
    expect(firstBad(filled({ h1: '', tickets: '' }))?.step).toBe(2)
    expect(stepsOf(filled({ kind: 'self_check' }))).toEqual(['kind', 'sides', 'size'])
    expect(firstBad(filled({ kind: 'self_check', question: '', h1: '' }))).toBeNull()
  })

  it('folds a step to one line and picks sides for what differs', () => {
    expect(summary('sides', filled())).toBe(`A medium effort, B low effort. Both with ${friendlyModel(OPUS)}`)
    expect(summary('expect', filled())).toContain('At least 5 points.')
    expect(sidesFor('model')).toEqual({ a: SONNET, b: OPUS })
    expect(sidesFor('effort')).toEqual({ a: 'medium', b: 'high' })
  })
})

describe('the request bodies', () => {
  it('a new Planner draft carries the whole plan, with looks that fit the tickets and a sentence for a blank background', () => {
    const body = toBody(filled())
    expect(body).toEqual({
      mode: 'trial', question: 'Does low effort plan small tickets as well as medium effort?', background: 'Nothing known yet.', h1: 'Low effort names the right files as often.',
      h0: blank().h0, change: { field: 'planner_effort', a: { model: OPUS, effort: 'medium' }, b: { model: OPUS, effort: 'low' } }, min_difference: 0.05,
      tickets: 20, budget_usd: 15, main_measure: 'file_match', side_measures: ['cost_usd'], looks: [10, 20],
    })
    expect(toBody(filled({ tickets: '10' })).looks).toEqual([10])
  })

  it('a change of model keeps one effort on both sides', () => {
    const body = toBody(filled({ field: 'model', ...sidesFor('model'), effort: 'high' }))
    expect(body.change).toEqual({ field: 'planner_model', a: { model: SONNET, effort: 'high' }, b: { model: OPUS, effort: 'high' } })
  })

  it('an edit sends looks only when the tickets changed and main_measure only when the draft has none', () => {
    const draft = labDetail({ id: 68, state: 'draft', replicates: null, tickets: 20, looks: [10, 20], main_measure: 'file_match' })
    const same = toBody(filled(), draft)
    expect(same).not.toHaveProperty('looks')
    expect(same).not.toHaveProperty('main_measure')
    expect(toBody(filled({ tickets: '30' }), draft).looks).toEqual([10, 20, 30])
    expect(toBody(filled(), { ...draft, main_measure: '' }).main_measure).toBe('file_match')
  })

  it('a self-check sends the template only when it is new; a replication sends only the budget', () => {
    const self = filled({ kind: 'self_check', model: SONNET, effort: 'high' })
    expect(toBody(self)).toEqual({ template: 'same-against-same', model: SONNET, effort: 'high', tickets: 20, budget_usd: 15 })
    const draft = labDetail({ id: 70, state: 'draft', replicates: null, self_check: 'same_against_same' })
    expect(toBody(self, draft)).toEqual({ model: SONNET, effort: 'high', tickets: 20, budget_usd: 15 })
    expect(toBody(filled({ budget_usd: '40' }), labDetail({ id: 71, state: 'draft', replicates: 12 }))).toEqual({ budget_usd: 40 })
  })
})

describe('a draft read back into the form', () => {
  const draft = (over: Parameters<typeof labDetail>[0] extends infer T ? Partial<T> : never = {}) => labDetail({ id: 68, state: 'draft', replicates: null, ...over })

  it('prefills a complete draft and opens its last step', () => {
    const f = fromDraft(draft({ change: { field: 'planner_effort', a: 'high', b: 'low' }, sides: { a: { model: OPUS, effort: 'high' }, b: { model: OPUS, effort: 'low' } } }))!
    expect(f).toMatchObject({ kind: 'planner', field: 'effort', model: OPUS, a: 'high', b: 'low', tickets: '24', budget_usd: '26', min_difference: '5', at: 3 })
  })

  it('opens the first step with a gap', () => {
    const f = fromDraft(draft({ h1: '', missing: ['h1'], tickets: null }))!
    expect(f.at).toBe(2)
    expect(fromDraft(draft({ question: '', missing: ['question'] }))!.at).toBe(0)
  })

  it('reads a self-check and a draft with no change yet', () => {
    expect(fromDraft(draft({ self_check: 'same_against_same' }))).toMatchObject({ kind: 'self_check', model: OPUS, effort: 'medium', at: 2 })
    expect(fromDraft(draft({ change: null, sides: null, missing: ['change'] }))).toMatchObject({ field: 'effort', a: 'medium', b: 'high', at: 1 })
  })

  it('returns null when the form would lose something', () => {
    expect(fromDraft(draft({ mode: 'explore' }))).toBeNull()
    expect(fromDraft(draft({ change: { field: 'planner_model_effort', a: {}, b: {} } }))).toBeNull()
    expect(fromDraft(draft({ sides: null }))).toBeNull()
    expect(fromDraft(draft({ sides: { a: { model: OPUS, effort: 'high' }, b: { model: SONNET, effort: 'low' } } }))).toBeNull() // the model differs where only the effort should
  })

  it('reads a replication without its change', () => {
    expect(fromDraft(draft({ replicates: 12, sides: null }))).toMatchObject({ budget_usd: '26', at: 3 })
  })
})

describe('the kept text', () => {
  const key = keptKey('widgets', null)
  beforeEach(() => { window.sessionStorage.clear(); dropKept(key) })

  it('is kept per repo and draft, and dropped', () => {
    writeKept(key, filled({ at: 1, max: 1 }))
    expect(readKept(key)).toMatchObject({ question: expect.stringContaining('low effort'), at: 1 })
    expect(readKept(keptKey('widgets', 68))).toBeNull()
    expect(readKept(keptKey('other', null))).toBeNull()
    dropKept(key)
    expect(readKept(key)).toBeNull()
  })

  it('ignores a value that cannot be read or has the wrong shape', () => {
    window.sessionStorage.setItem(key, '{not json')
    expect(readKept(key)).toBeNull()
    window.sessionStorage.setItem(key, JSON.stringify({ ...filled(), at: 'x' }))
    expect(readKept(key)).toBeNull()
    window.sessionStorage.setItem(key, JSON.stringify({ ...filled(), kind: 'explore' }))
    expect(readKept(key)).toBeNull()
  })
})
