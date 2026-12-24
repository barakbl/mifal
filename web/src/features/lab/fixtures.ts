// Lab list data for tests, the phone audit and the spec screenshots (#1418). It mirrors the design's many-items state: two that wait
// for you, one running, two drafts and 64 ended, with the chance sentence the server writes for 63 counted Trials.
import type { LabCount, LabExperimentDetail, LabList, LabListItem, LabResult, LabVerdict } from '@/lib/api/types'

const day = (d: number) => `2026-12-${String(d).padStart(2, '0')}T09:30:00+00:00`

export function labItem(over: Partial<LabListItem> & { id: number }): LabListItem {
  return {
    repo: 'alpha', mode: 'trial', state: 'decided', version: 1, previous_id: null, locked_at: null, replicates: null, question: `Experiment ${over.id}: does the change help?`, verdict: null, result: null,
    budget_usd: 20, pause_code: '', pause_reason: '', self_check: '', no_wait: false, created: day(1), updated: day(2), spent_usd: 0, progress: null, ...over,
  }
}

export const CHANCE_63 = '63 Trials counted. By chance alone, expect about 3 of them to show a difference that is not real.'

export const COUNT_63: LabCount = {
  counted: 63, with_difference: 9, expected_false: 3.2, chance_text: CHANCE_63,
  text: '63 Trials counted, 9 with a difference. Expected false results: 3.2. If nothing really differed, about 1 in 20 Trials would still show a difference by chance.',
}

export const COUNT_NONE: LabCount = { counted: 0, with_difference: 0, expected_false: 0, chance_text: '', text: '0 Trials counted, 0 with a difference. Expected false results: 0.0. If nothing really differed, about 1 in 20 Trials would still show a difference by chance.' }

const VERDICTS = ['leaning', 'no_difference_seen', 'worse', 'not_proven', 'clear'] as const
const SIDES = ['Planner with High effort against low effort', 'Planner with Sonnet 5.6 against Haiku 5.5', 'Planner with Opus 5.6 against Sonnet 5.6', 'Planner with Max effort against high effort']

/** Sixty-four ended experiments, newest first by number: 64 and 63 are written out, the rest are generated. */
function ended(): LabListItem[] {
  const out: LabListItem[] = [
    labItem({ id: 64, question: 'Does high effort help the Planner name the right files?', verdict: 'leaning', result: { mean_difference: 0.045 }, budget_usd: 20, spent_usd: 13.62, updated: day(22) }),
    labItem({ id: 63, state: 'stopped', question: 'Is max effort worth its price for the Planner?', budget_usd: 32, spent_usd: 7.17, updated: day(11) }),
  ]
  for (let id = 62; id >= 1; id--) {
    // 58 is the owner's self-check: counted, but nothing to decide, so it sits under Ended
    const selfCheck: Partial<LabListItem> = id === 58 ? { state: 'counted', self_check: 'same_against_same', question: 'Does the Lab find no difference when both sides are the same?', verdict: 'no_difference_seen' } : {}
    out.push(labItem({
      id, question: `${SIDES[id % SIDES.length]}: who names the right files?`, verdict: VERDICTS[id % VERDICTS.length], result: { mean_difference: id % 2 ? 0.03 : -0.03 },
      budget_usd: 40, spent_usd: Math.round((2 + (id % 23)) * 100) / 100, updated: new Date(Date.UTC(2026, 11, 8) - (62 - id) * 2 * 86_400_000).toISOString(), ...selfCheck,
    }))
  }
  return out
}

export const MANY: LabList = {
  count: COUNT_63,
  items: [
    labItem({ id: 69, state: 'draft', question: 'When a ticket touches the order list, the supplier pages, the price rules and the monthly invoice all at once, does the Planner name more of the files with a plan that is longer?', budget_usd: null, updated: day(23) }),
    labItem({ id: 68, state: 'draft', question: 'Is low effort enough for the Planner on small tickets?', budget_usd: 20, updated: day(20) }),
    labItem({ id: 67, state: 'waiting', replicates: 12, question: 'Does high effort still help the Planner name the right files, on other tickets?', budget_usd: 26, updated: day(23) }),
    labItem({ id: 66, state: 'running', question: 'Does Fable 5.2 name the right files more often than Opus 5.6?', budget_usd: 36, spent_usd: 10.72, updated: day(21), progress: { tickets: 20, counted: 7, left_out: 0, to_come: 13 } }),
    labItem({ id: 65, state: 'counted', question: 'Does Sonnet 5.6 name the right files more often than Haiku 5.5?', verdict: 'clear', result: { mean_difference: 0.12 }, budget_usd: 14, spent_usd: 9.84, updated: day(22) }),
    ...ended(),
  ].sort((a, b) => b.id - a.id),
}

export const EMPTY: LabList = { items: [], count: COUNT_NONE }

const PLAN = {
  stop_reason: '', locked_at: null, plan_hash: '', source: 'owner', background: 'Experiment 12 leaned towards high effort by 5.1 points, but its range still touched zero. This one repeats it on tickets that were not used before.',
  background_refs: ['Experiment 12'], h1: 'With high effort the Planner names the right files more often than with medium effort.',
  h0: 'Both sides name the right files equally often. Any difference is chance.', other_explanations: '', change: { field: 'planner_effort', a: 'medium', b: 'high' },
  jobs: { items: [] }, step: 'planner', main_measure: 'file_match', side_measures: ['cost_usd'], min_difference: 0.05, tickets: 24, looks: [12, 24], budget: null,
  estimate: {
    usd: 19.92, hours: 3.5, text: 'about $19.92 and 3.5 hours, from 68 past Planner steps with these models and efforts',
    sides: { a: { basis: 'history', usd: 0.32, minutes: 3.9, samples: 34 }, b: { basis: 'history', usd: 0.51, minutes: 4.9, samples: 34 } },
  },
  sides: { a: { model: 'claude-opus-5-6', effort: 'medium' }, b: { model: 'claude-opus-5-6', effort: 'high' } }, missing: [],
} satisfies Partial<LabExperimentDetail>

/** One experiment as the server reads it (#1419): a waiting Trial of the Planner that repeats experiment 12, unless `over` says otherwise. */
export function labDetail(over: Partial<LabExperimentDetail> & { id: number }): LabExperimentDetail {
  const { spent_usd: _spent, result: _result, ...row } = labItem({ state: 'waiting', replicates: 12, budget_usd: 26, question: 'Does high effort still help the Planner name the right files, on other tickets?', ...(over as Partial<LabListItem> & { id: number }), result: null })
  void _spent
  void _result
  return { ...row, ...PLAN, limit_note: LIMIT_NOTE, events: [], result: null, ...over }
}

export const LIMIT_NOTE =
  'File match only says whether the plan named the right files. It does not say whether the code that followed was good. The merged files were written by following an older plan, so this measure leans to the kind of Planner that wrote it.'

interface ResultFacts { mean: number; low: number; high: number; better: number; equal: number; worse: number; a: number[]; b: number[] }
// per side: file match, cost of one plan, minutes of one plan, cost of all plans (the design's numbers, #1408)
const FACTS: Record<string, ResultFacts> = {
  clear: { mean: 0.095, low: 0.057, high: 0.133, better: 15, equal: 3, worse: 2, a: [0.61, 0.12, 1.9, 2.4], b: [0.7, 0.36, 3.6, 7.2] },
  leaning: { mean: 0.055, low: -0.004, high: 0.114, better: 7, equal: 2, worse: 3, a: [0.61, 0.22, 2.8, 2.69], b: [0.66, 0.75, 5.2, 8.95] },
  no_difference_seen: { mean: 0.002, low: -0.011, high: 0.014, better: 7, equal: 7, worse: 6, a: [0.61, 0.51, 4.9, 10.2], b: [0.61, 0.78, 6.1, 15.6] },
  worse: { mean: -0.093, low: -0.138, high: -0.048, better: 2, equal: 2, worse: 12, a: [0.61, 0.51, 4.9, 8.1], b: [0.51, 0.12, 1.9, 1.93] },
  not_proven: { mean: 0.016, low: -0.089, high: 0.121, better: 4, equal: 2, worse: 4, a: [0.61, 0.36, 3.6, 3.6], b: [0.63, 0.51, 4.9, 5.1] },
  self_check: { mean: 0.001, low: -0.009, high: 0.011, better: 4, equal: 5, worse: 3, a: [0.61, 0.32, 3.9, 3.8], b: [0.61, 0.32, 3.9, 3.86] },
}

/** The server's result of an ended Trial, with the design's numbers: one of the five verdicts, or `self_check` (two equal sides that came out equal). */
export function labResult(kind: LabVerdict | 'self_check', over: Partial<LabResult> = {}): LabResult {
  const f = FACTS[kind]
  const n = f.better + f.equal + f.worse
  const side = (x: number[]) => ({ tickets: n, mean_file_match: x[0], mean_cost_usd: x[1], mean_minutes: x[2], cost_usd: x[3] })
  return {
    verdict: kind === 'self_check' ? 'no_difference_seen' : kind, reason: 'p 0.004 is under the limit 0.05', stopped_early: false, n,
    counts: { n, b_better: f.better, a_better: f.worse, equal: f.equal, text: `better on ${f.better}, worse on ${f.worse}, equal on ${f.equal} of ${n}` },
    mean_difference: f.mean, low: f.low, high: f.high, p: 0.004, limit: 0.05, sides: { a: side(f.a), b: side(f.b) },
    left_out: [{ ticket: 229, reason: 'planning failed twice' }, { ticket: 250, reason: 'planning failed twice' }], rows: [], limit_note: LIMIT_NOTE, ...over,
  }
}

/** An ended experiment as the server reads it, with its result; `self_check` makes it the self-check of two equal sides. */
export function labEnded(kind: LabVerdict | 'self_check', over: Partial<LabExperimentDetail> & { id: number }): LabExperimentDetail {
  const self = kind === 'self_check'
  const result = labResult(kind)
  const sides = self ? { a: { model: 'claude-opus-5-6', effort: 'medium' }, b: { model: 'claude-opus-5-6', effort: 'medium' } } : { a: { model: 'claude-opus-5-6', effort: 'medium' }, b: { model: 'claude-opus-5-6', effort: 'high' } }
  return labDetail({
    state: 'counted', replicates: null, verdict: result.verdict, result, self_check: self ? 'same_against_same' : '', sides, tickets: result.n + 2, min_difference: 0.05,
    change: { field: 'planner_effort', a: 'medium', b: self ? 'medium' : 'high' }, locked_at: '2026-11-18T10:00:00+00:00', budget_usd: 14,
    budget: { limit_usd: 14, spent_usd: 9.84, held_usd: 0, left_usd: 4.16 },
    events: [{ at: '2026-11-22T10:00:00+00:00', kind: 'state', from_state: 'running', to_state: 'counted', who: 'lab', note: '' }], ...over,
  })
}
