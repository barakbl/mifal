// Lab list data for tests, the phone audit and the spec screenshots (#1418). It mirrors the design's many-items state: two that wait
// for you, one running, two drafts and 64 ended, with the chance sentence the server writes for 63 counted Trials.
import type { LabCount, LabExperimentDetail, LabList, LabListItem } from '@/lib/api/types'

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
  const { spent_usd: _spent, ...row } = labItem({ state: 'waiting', replicates: 12, budget_usd: 26, question: 'Does high effort still help the Planner name the right files, on other tickets?', ...over })
  void _spent
  return { ...row, ...PLAN, ...over }
}
