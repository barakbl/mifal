import { beforeEach, describe, expect, it } from 'vitest'
import { friendlyModel, OPUS, SONNET } from '@/lib/models'
import { labAsk, labDetail, labEnded, labStopped } from './fixtures'
import {
  blank, BUDGET_ERROR, BUDGET_HINT, check, dropKept, firstBad, formOfAnswer, fromDraft, keptBasis, keptKey, readKept, repeatOf, sidesFor, stepsOf, summary, TICKETS_ERROR, TICKETS_HINT, toBody, whyOf, withMeasure, withoutWhy, writeKept,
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

  it('keeps the time of the draft it was typed on next to the form, and readKept does not hand it on as a field (#1572)', () => {
    writeKept(key, filled({ at: 1, max: 1 }), '2026-12-20T10:00:00+00:00')
    expect(keptBasis(key)).toBe('2026-12-20T10:00:00+00:00')
    expect(readKept(key)).not.toHaveProperty('draft_updated')
    expect(readKept(key)).toMatchObject({ at: 1 })
    writeKept(key, filled({ at: 1, max: 1 }))
    expect(keptBasis(key)).toBeNull() // a copy with no stamp
    expect(readKept(key)).not.toBeNull()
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

describe('Repeat on other tickets (#1422)', () => {
  const ended = (over: Parameters<typeof labEnded>[1]) => labEnded('clear', { background: 'Nothing known yet.', ...over })

  it('a counted or decided Trial is saved as a replication of itself: the whole plan is read, the form opens on its last step', () => {
    for (const state of ['counted', 'decided'] as const) {
      const r = repeatOf(ended({ id: 65, state, replicates: null }))!
      expect(r).toMatchObject({ id: 65, replicates: 65 })
      expect(r.form).toMatchObject({ kind: 'planner', field: 'effort', a: 'medium', b: 'high', budget_usd: '14', at: 3, max: 3 })
      expect(r.note).toBe('The plan is filled in from experiment 65. The Lab picks tickets that were not used there.')
    }
  })

  it('a replication, in any ended state, repeats its original, whose plan it shares', () => {
    for (const state of ['counted', 'decided', 'stopped'] as const) {
      const r = repeatOf(ended({ id: 70, state, replicates: 65 }))!
      expect(r.replicates).toBe(65)
      expect(r.form).toMatchObject({ field: 'effort', a: 'medium', b: 'high' }) // read in full, not the blank form's defaults
      expect(r.note).toContain('The plan is filled in from experiment 70.')
    }
  })

  it('a stopped Trial becomes a new draft whose background names the old one and why it was stopped', () => {
    const r = repeatOf(ended({ id: 63, state: 'stopped', replicates: null, stop_reason: 'It costs too much.', background: 'Experiment 12 leaned to B.' }))!
    expect(r.replicates).toBeNull()
    expect(r.form.background).toBe('Experiment 12 leaned to B.\n\nRepeats experiment 63, which was stopped: It costs too much.')
    expect(r.note).toBe('The plan is filled in from experiment 63. The Lab picks the least-used tickets first.')
    expect(repeatOf(ended({ id: 63, state: 'stopped', stop_reason: '' }))!.form.background).toBe('Repeats experiment 63, which was stopped') // no reason, and "Nothing known yet." is dropped
  })

  it('a self-check becomes a new self-check', () => {
    const r = repeatOf(labEnded('self_check', { id: 58 }))!
    expect(r.replicates).toBeNull()
    expect(r.form).toMatchObject({ kind: 'self_check', model: OPUS, effort: 'medium', at: 2 })
    expect(toBody(r.form, null, r.replicates)).toMatchObject({ template: 'same-against-same', model: OPUS, effort: 'medium' })
  })

  it('an Explore, and a stopped Trial whose plan the form cannot show, are not repeated here', () => {
    const both = { field: 'planner_model_effort', a: {}, b: {} } as const
    expect(repeatOf(ended({ id: 9, mode: 'explore' }))).toBeNull()
    expect(repeatOf(ended({ id: 9, state: 'stopped', replicates: null, change: both }))).toBeNull() // a new draft needs the sides
  })

  it('a counted or decided Trial that changes model and effort together is still repeated: a replication asks only the budget (R62)', () => {
    const both = { field: 'planner_model_effort', a: {}, b: {} } as const
    for (const state of ['counted', 'decided'] as const) {
      const r = repeatOf(ended({ id: 9, state, replicates: null, change: both }))!
      expect(r).toMatchObject({ id: 9, replicates: 9, bare: true })
      expect(r.form).toMatchObject({ budget_usd: '14', at: 3, max: 3 })
      r.form.budget_usd = '12.5'
      expect(toBody(r.form, null, r.replicates)).toEqual({ replicates: 9, budget_usd: 12.5 })
    }
    expect(repeatOf(ended({ id: 70, state: 'stopped', replicates: 9, change: both }))).toMatchObject({ replicates: 9, bare: true }) // a replication repeats its original
    expect(repeatOf(ended({ id: 65, state: 'counted', replicates: null }))!.bare).toBe(false)
  })

  it('a replication is saved with its original and the budget only; anything else is a normal draft body', () => {
    const r = repeatOf(ended({ id: 65, state: 'counted' }))!
    r.form.budget_usd = '12.5'
    expect(toBody(r.form, null, r.replicates)).toEqual({ replicates: 65, budget_usd: 12.5 })
    expect(toBody(r.form, null, null)).toMatchObject({ mode: 'trial', tickets: 22, budget_usd: 12.5, main_measure: 'file_match' })
  })

  describe('a stopped Trial repeated as a new draft keeps the plan the form does not show (#1572)', () => {
    const stopped = (over: Partial<Parameters<typeof labStopped>[0]> = {}) => labStopped({
      id: 63, source: 'explore:5', other_explanations: 'Opus may be slower.', looks: [5, 10, 20], side_measures: ['cost_usd', 'minutes'], tickets: 20, main_measure: 'file_match', ...over,
    })
    const body = (r: NonNullable<ReturnType<typeof repeatOf>>) => toBody(r.form, null, r.replicates, r.from)

    it('has the same source, other explanations, looks and side measures as the first one', () => {
      const first = stopped()
      const r = repeatOf(first)!
      expect(r.replicates).toBeNull()
      expect(body(r)).toMatchObject({
        source: first.source, other_explanations: first.other_explanations, looks: first.looks, side_measures: first.side_measures, main_measure: 'file_match', tickets: 20,
      })
    })

    it('without the carried fields the plan would lose them (the body of the form alone)', () => {
      const r = repeatOf(stopped())!
      const alone = toBody(r.form, null, r.replicates)
      expect(alone).not.toHaveProperty('source')
      expect(alone.looks).toEqual([10, 20])
    })

    it('computes the looks again only when the number of tickets changed', () => {
      const r = repeatOf(stopped())!
      r.form.tickets = '30'
      expect(body(r).looks).toEqual([10, 20, 30])
      expect(body(r)).toMatchObject({ source: 'explore:5', side_measures: ['cost_usd', 'minutes'] })
    })

    it('a changed main measure drops itself from the side measures, and a plan with none gets the usual one', () => {
      const r = repeatOf(stopped())!
      r.form.measure = 'cost_usd'
      expect(body(r)).toMatchObject({ main_measure: 'cost_usd', side_measures: ['minutes'] })
      const single = repeatOf(stopped({ side_measures: ['cost_usd'] }))!
      single.form.measure = 'cost_usd'
      expect(body(single).side_measures).toEqual(['file_match'])
    })

    it('a Trial that had no side measures has none when repeated, and a changed main measure does not invent one', () => {
      const r = repeatOf(stopped({ side_measures: [] }))!
      expect(body(r).side_measures).toEqual([])
      r.form.measure = 'cost_usd'
      expect(body(r).side_measures).toEqual([])
    })

    it('leaves an empty source and empty other explanations out, and takes the older name of file match as the same measure', () => {
      const r = repeatOf(stopped({ source: '', other_explanations: '', main_measure: 'right_files' }))!
      const b = body(r)
      expect(b).not.toHaveProperty('source')
      expect(b).not.toHaveProperty('other_explanations')
      expect(b.side_measures).toEqual(['cost_usd', 'minutes'])
    })

    it('a replication and a self-check carry nothing and send the same request as before', () => {
      const rep = repeatOf(ended({ id: 65, state: 'counted' }))!
      expect(rep.from).toBeNull()
      expect(body(rep)).toEqual({ replicates: 65, budget_usd: 14 })
      const self = repeatOf(labEnded('self_check', { id: 58 }))!
      expect(self.from).toBeNull()
      expect(body(self)).toEqual(toBody(self.form, null, self.replicates))
    })
  })

  it('the kept text of a repeat has its own key', () => {
    expect(keptKey('widgets', null, 65)).toBe('mifal.lab.form.widgets.repeat.65')
    expect(keptKey('widgets', null, 65)).not.toBe(keptKey('widgets', null))
    expect(keptKey('widgets', 68)).toBe('mifal.lab.form.widgets.edit.68')
  })
})


describe('a plan drafted from a question (#1462)', () => {
  const answer = () => labAsk('draft').result!
  const form = () => formOfAnswer(answer().plan!, answer().sides, answer().why)!

  it('fills every field of the form, opens the last step and keeps the reasons', () => {
    const f = form()
    expect(f).toMatchObject({
      kind: 'planner', field: 'effort', model: 'claude-opus-5-6', a: 'medium', b: 'high', min_difference: '5', tickets: '20', budget_usd: '24', at: 3, max: 3,
      question: 'Do brain notes help the Planner name the right files?',
    })
    expect(f.why?.tickets).toBe('Twenty tickets give a fair look.')
    expect(firstBad(f)).toBeNull()
  })

  it('writes the same plan the form writes: the reasons are never sent', () => {
    const body = toBody(form())
    expect(body).toMatchObject({ mode: 'trial', main_measure: 'file_match', side_measures: ['cost_usd'], looks: [10, 20], min_difference: 0.05, tickets: 20, budget_usd: 24 })
    expect(JSON.stringify(body)).not.toContain('Twenty tickets')
    expect(body).not.toHaveProperty('why')
  })

  it.each([
    ['a change of model and effort together', { change: { field: 'planner_model_effort', a: { model: 'x', effort: 'low' }, b: { model: 'y', effort: 'high' } } }],
    ['a change the form does not know', { change: { field: 'planner_temperature', a: 'cold', b: 'warm' } }],
    ['a measure the form does not write', { main_measure: 'taste' }],
    ['a smallest difference the form refuses (under one point)', { min_difference: 0.004 }],
    ['more tickets than the form takes', { tickets: 61 }],
  ])('is null for %s', (_name, over) => {
    expect(formOfAnswer({ ...answer().plan!, ...over }, answer().sides, answer().why)).toBeNull()
  })

  it.each([
    ['brain notes', { change: { field: 'planner_brain_notes', a: true, b: false } }, { field: 'brain', a: 'on', b: 'off' }],
    ['a turn limit', { change: { field: 'planner_turns', a: 20, b: 40 } }, { field: 'turns', a: '20', b: '40' }],
    ['instructions', { change: { field: 'planner_instructions', a: { source: 'today', text: 'x' }, b: { source: 'commit', ref: 'abc1234', text: 'y' } } }, { field: 'instructions', a: 'today', b: 'commit', b_commit: 'abc1234' }],
    ['a cost measure', { main_measure: 'cost_usd', min_difference: 0.5 }, { measure: 'cost_usd', min_difference: '0.5' }],
    ['a ratio measure', { main_measure: 'cost_usd/hits', min_difference: 0.1 }, { measure: '__ratio__' }],
  ])('fills the form for %s', (_name, over, expected: Record<string, string>) => {
    const f = formOfAnswer({ ...answer().plan!, ...over }, answer().sides, answer().why)
    expect(f).not.toBeNull()
    if (expected.measure === '__ratio__') expect(f).toMatchObject({ top: 'cost_usd', bottom: 'hits' })
    else expect(f).toMatchObject(expected)
    expect(f).toMatchObject({ at: 3, max: 3 })
  })

  it('is null when the sides differ in more than the change, or are unknown', () => {
    const plan = answer().plan!
    expect(formOfAnswer(plan, null, {})).toBeNull()
    expect(formOfAnswer(plan, { a: { model: 'sonnet', effort: 'medium' }, b: { model: 'opus', effort: 'high' } }, {})).toBeNull()
  })

  it('a reason goes when its field is edited, and only then', () => {
    const f = form()
    expect(whyOf(f, 'size').map((w) => w.key)).toEqual(['tickets', 'budget'])
    const edited = { ...f, ...withoutWhy(f, { tickets: '30' }) }
    expect(whyOf(edited, 'size').map((w) => w.key)).toEqual(['budget'])
    expect(whyOf({ ...f, ...withoutWhy(f, { b: 'low' }) }, 'sides')).toEqual([])
    expect(withoutWhy(blank(), { tickets: '30' })).toEqual({ tickets: '30' })
  })

  it('a form kept with reasons, or without them, is read back', () => {
    const key = keptKey('widgets', null)
    writeKept(key, form())
    expect(readKept(key)?.why?.tickets).toBe('Twenty tickets give a fair look.')
    const { why: _why, ...bare } = form()
    void _why
    writeKept(key, bare)
    expect(readKept(key)).not.toBeNull()
    dropKept(key)
  })
})

describe('the Planner blocks of #1461', () => {
  const body = (over: Partial<WizardForm>) => toBody(filled(over))

  it('writes the brain notes as on against off, the turn limit as numbers and the instructions as today, a commit or a text', () => {
    expect(body({ field: 'brain', ...sidesFor('brain') }).change).toEqual({ field: 'planner_brain_notes', a: true, b: false })
    expect(body({ field: 'turns', ...sidesFor('turns'), a: '12', b: '30' }).change).toEqual({ field: 'planner_turns', a: 12, b: 30 })
    const f = { field: 'instructions' as const, a: 'today', b: 'commit', b_commit: ' ABC1234 ' }
    expect(body(f).change).toEqual({ field: 'planner_instructions', a: 'today', b: 'commit:abc1234' })
    const file = { field: 'instructions' as const, a: 'file', a_text: 'Plan well.', a_name: 'v2.md', b: 'today' }
    expect(body(file).change).toEqual({ field: 'planner_instructions', a: { text: 'Plan well.', name: 'v2.md' }, b: 'today' })
  })

  it('checks the sides of each new change', () => {
    expect(check('sides', filled({ field: 'turns', a: '0', b: '501' }))).toEqual({ a: 'Enter a whole number from 1 to 500.', b: 'Enter a whole number from 1 to 500.' })
    expect(check('sides', filled({ field: 'turns', a: '20', b: '20' })).b).toMatch(/the same/)
    expect(check('sides', filled({ field: 'instructions', a: 'today', b: 'commit', b_commit: 'xyz' })).b_commit).toMatch(/Enter a commit/)
    expect(check('sides', filled({ field: 'instructions', a: 'today', b: 'file' })).b_file).toMatch(/Choose a file/)
    expect(check('sides', filled({ field: 'instructions', a: 'today', b: 'today' })).b).toMatch(/the same/)
    expect(check('sides', filled({ field: 'brain', ...sidesFor('brain') }))).toEqual({})
  })

  it('sends a measure of cost, minutes or turns in its own unit and never repeats it as a side measure', () => {
    const cost = body({ measure: 'cost_usd', min_difference: '0.25' })
    expect(cost).toMatchObject({ main_measure: 'cost_usd', min_difference: 0.25, side_measures: ['file_match'] })
    expect(body({ measure: 'minutes', min_difference: '2' })).toMatchObject({ main_measure: 'minutes', min_difference: 2, side_measures: ['cost_usd'] })
    expect(body({ measure: 'ratio', top: 'cost_usd', bottom: 'hits', min_difference: '0.1' })).toMatchObject({ main_measure: 'cost_usd/hits', min_difference: 0.1 })
    expect(check('expect', filled({ h1: 'x', measure: 'cost_usd', min_difference: '0' })).min_difference).toMatch(/above 0/)
    expect(check('expect', filled({ h1: 'x', measure: 'ratio', top: 'cost_usd', bottom: 'cost_usd' })).bottom).toMatch(/two different/)
  })

  it('moves the text of the null hypothesis and the smallest difference with the measure while they are the default', () => {
    const f = filled({ min_difference: '5' })
    const patch = withMeasure(f, { measure: 'cost_usd' })
    expect(patch.h0).toMatch(/cost the same/)
    expect(patch.min_difference).toBe('0.1')
    expect(withMeasure({ ...f, h0: 'My own words.', min_difference: '7' }, { measure: 'turns' })).toEqual({ measure: 'turns' })
  })

  it('reads the new changes and the measure back from a draft, and keeps the plan the form cannot show out', () => {
    const turns = fromDraft(labDetail({ id: 80, state: 'draft', replicates: null, change: { field: 'planner_turns', a: 20, b: 40 }, main_measure: 'minutes', min_difference: 2 }))!
    expect(turns).toMatchObject({ field: 'turns', a: '20', b: '40', measure: 'minutes', min_difference: '2' })
    const brain = fromDraft(labDetail({ id: 81, state: 'draft', replicates: null, change: { field: 'planner_brain_notes', a: true, b: false }, main_measure: 'cost_usd/hits' }))!
    expect(brain).toMatchObject({ field: 'brain', a: 'on', b: 'off', measure: 'ratio', top: 'cost_usd', bottom: 'hits' })
    const ins = fromDraft(labDetail({
      id: 82, state: 'draft', replicates: null,
      change: { field: 'planner_instructions', a: { source: 'today', ref: '', text: 'x', instructions: 'today (1)' }, b: { source: 'commit', ref: 'abc1234', text: 'y', instructions: 'commit abc1234' } },
    }))!
    expect(ins).toMatchObject({ field: 'instructions', a: 'today', b: 'commit', b_commit: 'abc1234' })
    expect(fromDraft(labDetail({ id: 83, state: 'draft', replicates: null, change: { field: 'planner_brain_notes', a: false, b: true } }))).toBeNull()
  })

  it('summarises the new sides in words', () => {
    expect(summary('sides', filled({ field: 'brain', ...sidesFor('brain') }))).toMatch(/A with the brain notes, B without them/)
    expect(summary('sides', filled({ field: 'turns', a: '10', b: '30' }))).toBe('A at most 10 turns, B at most 30 turns')
    expect(summary('sides', filled({ field: 'instructions', a: 'today', b: 'commit', b_commit: 'abc1234def' }))).toBe("A today's instructions, B the instructions of commit abc1234")
  })

  it('reads a form kept before the new fields as a form with their defaults', () => {
    const key = keptKey('widgets', null)
    const old: Record<string, unknown> = { ...filled() }
    for (const k of ['a_commit', 'b_commit', 'a_text', 'b_text', 'a_name', 'b_name', 'measure', 'top', 'bottom']) delete old[k]
    window.sessionStorage.setItem(key, JSON.stringify(old))
    expect(readKept(key)).toMatchObject({ measure: 'file_match', top: 'cost_usd', bottom: 'hits', a_commit: '' })
    dropKept(key)
  })
})
