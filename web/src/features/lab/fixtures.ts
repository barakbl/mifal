// Lab list data for tests, the phone audit and the spec screenshots (#1418). It mirrors the design's many-items state: two that wait
// for you, one running, two drafts and 64 ended, with the chance sentence the server writes for 63 counted Trials.
import type { LabAsk, LabAskResult, LabBefore, LabBlocks, LabCount, LabExperimentDetail, LabList, LabListItem, LabResult, LabTicketPlans, LabTicketRow, LabTicketSide, LabVerdict } from '@/lib/api/types'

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
  decision: null, decision_note: '', ticket_rows: null, stopped_sides: null,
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

const TICKET_TITLES: [number, string][] = [
  [212, 'Show the delivery date in the order list'], [215, 'Let a buyer cancel an order within an hour'], [219, 'The search forgets its filters after going back'],
  [223, 'Export the monthly invoice as a PDF'], [226, 'Warn when stock is lower than the order'], [231, 'Two people edit one order and the last one wins'],
  [234, 'Add a dark theme to the supplier pages'], [238, 'Upload of a large price list times out'], [241, 'Round prices the same way everywhere'],
  [245, 'Remind a buyer of an unpaid invoice'], [248, 'The cart shows a removed item after a reload'], [252, 'Give each supplier its own delivery days'],
  [256, 'Sort the order list by any column'], [259, 'Sign in again without losing the form'], [263, 'Show why a payment was refused'],
  [267, 'Copy an old order into a new one'], [271, 'Print a delivery note for one order'], [274, 'Mark an order as paid by hand'],
  [277, 'Let a supplier pause an offer'], [280, 'Show the last login on the account page'],
]
const LEFT_OUT_TITLES: Record<number, string> = { 229: 'Move the old mails to the new sender', 250: 'Resend a failed price alert' }
export const TICKET_TITLE_OF = (n: number) => TICKET_TITLES.find(([t]) => t === n)?.[1] ?? LEFT_OUT_TITLES[n] ?? ''

/** The server's ticket rows (#1422) for a result: its counts as better, equal and worse rows spread over the list, then the tickets left out. */
export function labTicketRows(r: LabResult): LabTicketRow[] {
  const c = r.counts
  const left = { better: c?.b_better ?? 0, equal: c?.equal ?? 0, worse: c?.a_better ?? 0 }
  const rows: LabTicketRow[] = []
  let i = 0
  while (left.better + left.equal + left.worse > 0 && i < TICKET_TITLES.length) {
    for (const outcome of ['better', 'equal', 'worse'] as const) {
      if (left[outcome] === 0 || i >= TICKET_TITLES.length) continue
      left[outcome]--
      const [ticket, title] = TICKET_TITLES[i]
      const a = Math.round((0.46 + ((i * 7) % 28) / 100) * 100) / 100
      const b = outcome === 'better' ? Math.round((a + 0.1) * 100) / 100 : outcome === 'worse' ? Math.round((a - 0.07) * 100) / 100 : a
      rows.push({ ticket, title, a, b, outcome, left_out: null })
      i++
    }
  }
  return [...rows, ...(r.left_out ?? []).map((l) => ({ ticket: l.ticket, title: LEFT_OUT_TITLES[l.ticket] ?? '', a: null, b: null, outcome: null, left_out: l.reason }))]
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
    events: [{ at: '2026-11-22T10:00:00+00:00', kind: 'state', from_state: 'running', to_state: 'counted', who: 'lab', note: '' }],
    ticket_rows: labTicketRows(result), ...over,
  })
}

/** A decided Trial: `labEnded` with the owner's decision written down on 22 Dec 2026. */
export function labDecided(kind: LabVerdict | 'self_check', decision: NonNullable<LabExperimentDetail['decision']>, note: string, over: Partial<LabExperimentDetail> & { id: number }): LabExperimentDetail {
  const e = labEnded(kind, { id: over.id })
  return {
    ...e, state: 'decided', decision, decision_note: note, updated: '2026-12-22T11:00:00+00:00',
    events: [...(e.events ?? []), { at: '2026-12-22T11:00:00+00:00', kind: 'state', from_state: 'counted', to_state: 'decided', who: 'you', note: note ? `${decision}: ${note}` : decision }], ...over,
  }
}

/** A Trial that was stopped after five counted tickets and one left out: no result, no verdict, its own averages (the design's experiment 11). */
export function labStopped(over: Partial<LabExperimentDetail> & { id: number }): LabExperimentDetail {
  const rows: LabTicketRow[] = [
    { ticket: 212, title: TICKET_TITLE_OF(212), a: 0.58, b: 0.62, outcome: 'better', left_out: null },
    { ticket: 215, title: TICKET_TITLE_OF(215), a: 0.64, b: 0.64, outcome: 'equal', left_out: null },
    { ticket: 219, title: TICKET_TITLE_OF(219), a: 0.71, b: 0.8, outcome: 'better', left_out: null },
    { ticket: 223, title: TICKET_TITLE_OF(223), a: 0.49, b: 0.46, outcome: 'worse', left_out: null },
    { ticket: 226, title: TICKET_TITLE_OF(226), a: 0.55, b: 0.61, outcome: 'better', left_out: null },
    { ticket: 229, title: TICKET_TITLE_OF(229), a: null, b: null, outcome: null, left_out: 'side B failed twice: timeout' },
  ]
  return labDetail({
    state: 'stopped', replicates: null, question: 'Is max effort worth its price for the Planner?', background: '', background_refs: [], budget_usd: 32, tickets: 20, locked_at: '2026-12-10T10:00:00+00:00',
    stop_reason: 'It costs more per ticket than I want to pay for plans. I will compare medium and high effort first.', change: { field: 'planner_effort', a: 'medium', b: 'max' },
    sides: { a: { model: 'claude-opus-5-6', effort: 'medium' }, b: { model: 'claude-opus-5-6', effort: 'max' } }, budget: { limit_usd: 32, spent_usd: 7.17, held_usd: 0, left_usd: 24.83 },
    events: [{ at: '2026-12-11T10:00:00+00:00', kind: 'state', from_state: 'running', to_state: 'stopped', who: 'you', note: 'It costs more per ticket than I want to pay for plans.' }],
    ticket_rows: rows,
    stopped_sides: {
      a: { tickets: 5, mean_file_match: 0.59, mean_cost_usd: 0.32, mean_minutes: 3.9, cost_usd: 1.6 },
      b: { tickets: 5, mean_file_match: 0.63, mean_cost_usd: 1.05, mean_minutes: 7, cost_usd: 5.25 },
    },
    ...over,
  })
}

const PLAN_MD = '# Plan\n\nChange the order list so that it shows the delivery date.\n\n- Read the date from the order.\n- Show it in a new column.\n\n## Test\n\nAdd a test for the column.'

/** Both plans of one ticket (GET .../tickets/<n>): A planned first and named two files, B named three; one file of each was merged. */
export function labTicketPlans(ticket: number, over: Partial<LabTicketPlans> = {}): LabTicketPlans {
  const side = (files: string[], hit: string[], cost: number, mins: number, match: number): LabTicketSide => ({
    model: 'claude-opus-5-6', effort: 'medium', plan_md: PLAN_MD, files, hit, file_match: match, cost_usd: cost, minutes: mins, error: '',
  })
  return {
    ticket, first: 'a', left_out: null, merged_files: ['server/orders.py', 'web/OrderList.tsx'],
    a: side(['server/orders.py', 'server/dates.py'], ['server/orders.py'], 0.32, 3.9, 0.5),
    b: { ...side(['server/orders.py', 'web/OrderList.tsx', 'web/dates.ts'], ['server/orders.py', 'web/OrderList.tsx'], 0.51, 4.9, 0.8), effort: 'high' },
    ...over,
  }
}

const FILE_MATCH_NOTE =
  'File match only says whether the plan named the right files. It does not say whether the code that followed was good. ' +
  'The merged files were written by following an older plan, so this measure leans to the kind of Planner that wrote it.'

const COST_NOTE = 'Cost, time and turns do not say whether the plan is good. A cheap plan that names the wrong files is no win: read file match next to it.'

/** The catalog of Lab blocks as the server gives it today (`GET /lab/blocks`, docs/api/1460-lab-blocks): the models and the efforts the wizard offers. */
export function labBlocks(over: Partial<LabBlocks> = {}): LabBlocks {
  return {
    steps: [{ id: 'planner', name: 'The Planner', sentence: 'The Planner step of an old ticket is replayed.' }],
    changes: [
      {
        id: 'planner_model', step: 'planner', name: 'The model', sentence: 'Which model the Planner uses.', type: 'choice', open: true, combines: [],
        // models.json order: the current id of each family, then its older ones; the labels are the server's
        values: [
          { value: 'claude-sonnet-5-6', label: 'Sonnet 5.6' }, { value: 'claude-sonnet-5-5', label: 'Sonnet 5.5' },
          { value: 'claude-opus-5-6', label: 'Opus 5.6' }, { value: 'claude-opus-5-5', label: 'Opus 5.5' }, { value: 'claude-haiku-5-5', label: 'Haiku 5.5' },
        ],
      },
      {
        id: 'planner_effort', step: 'planner', name: 'The effort', sentence: 'How hard the Planner thinks.', type: 'choice', open: false, combines: [],
        values: [
          { value: 'low', label: 'Low effort' }, { value: 'medium', label: 'Medium effort' }, { value: 'high', label: 'High effort' },
          { value: 'xhigh', label: 'Extra high effort' }, { value: 'max', label: 'Max effort' },
        ],
      },
      {
        id: 'planner_model_effort', step: 'planner', name: 'The model and the effort', sentence: 'Both at once: which model the Planner uses and how hard it thinks.',
        type: 'choice', open: false, combines: ['planner_model', 'planner_effort'], values: [],
      },
      {
        id: 'planner_brain_notes', step: 'planner', name: 'The brain notes', sentence: 'With or without the section "Brain briefing" in the Planner\'s prompt.',
        type: 'on_off', open: false, combines: [], values: [],
      },
      {
        id: 'planner_instructions', step: 'planner', name: 'The instructions', sentence: 'Which text the Planner\'s instructions have: today\'s, an older one, or a file.',
        type: 'text', open: false, combines: [], values: [],
      },
      { id: 'planner_turns', step: 'planner', name: 'The turn limit', sentence: 'How many turns the Planner may take.', type: 'number', open: false, combines: [], values: [] },
    ],
    measures: [
      { id: 'file_match', step: 'planner', name: 'File match', sentence: 'How well the plan names the files the merged change touched.', unit: 'fraction', direction: 'higher', spread: 0.29, limit_note: FILE_MATCH_NOTE },
      { id: 'right_files', step: 'planner', name: 'Right files', sentence: 'The same number as file match, under its older name.', unit: 'fraction', direction: 'higher', spread: 0.29, limit_note: FILE_MATCH_NOTE },
      { id: 'cost_usd', step: 'planner', name: 'Cost', sentence: 'What a plan cost.', unit: 'USD', direction: 'lower', spread: null, limit_note: COST_NOTE },
      { id: 'minutes', step: 'planner', name: 'Minutes', sentence: 'How long a plan took.', unit: 'minutes', direction: 'lower', spread: null, limit_note: COST_NOTE },
      { id: 'turns', step: 'planner', name: 'Turns', sentence: 'How many turns a plan took.', unit: 'turns', direction: 'lower', spread: null, limit_note: COST_NOTE },
    ],
    numbers: [
      { id: 'cost_usd', name: 'Cost', unit: 'USD', direction: 'lower' }, { id: 'minutes', name: 'Minutes', unit: 'minutes', direction: 'lower' },
      { id: 'turns', name: 'Turns', unit: 'turns', direction: 'lower' }, { id: 'file_match', name: 'File match', unit: 'fraction', direction: 'higher' },
      { id: 'recall', name: 'Recall', unit: 'fraction', direction: 'higher' }, { id: 'precision', name: 'Precision', unit: 'fraction', direction: 'higher' },
      { id: 'hits', name: 'Right files', unit: 'files', direction: 'higher' },
    ],
    ...over,
  }
}

// -- Ask in plain words (#1462) -----------------------------------------------------------------------------------------------

/** What the owner sees before a draft goes to approval: the server's words and numbers, as it would send them. */
export function labBefore(over: Partial<LabBefore> = {}): LabBefore {
  return {
    estimate: PLAN.estimate, budget_usd: 26, power: 0.62,
    power_text: 'If B is really better by 0.05, this plan finds it in about 62 of 100 Trials. In the rest it says "not proven" or "leaning".',
    count: COUNT_63, trials_text: CHANCE_63,
    earlier: { id: 65, state: 'counted', verdict: 'clear', question: 'Does Sonnet 5.6 name the right files more often than Haiku 5.5?', text: 'Experiment #65 tested the same blocks and ended with a clear difference.' },
    ...over,
  }
}

const ASK_PLAN = {
  mode: 'trial', source: 'owner', step: 'planner', question: 'Do brain notes help the Planner name the right files?', background: 'Nothing known yet.',
  h1: 'With high effort the Planner names more of the right files than with medium effort.', h0: 'Both efforts name the right files equally often.',
  other_explanations: '', background_refs: [], side_measures: ['cost_usd'], change: { field: 'planner_effort', a: { model: 'claude-opus-5-6', effort: 'medium' }, b: { model: 'claude-opus-5-6', effort: 'high' } },
  main_measure: 'file_match', min_difference: 0.05, tickets: 20, looks: [10, 20], budget_usd: 24,
}
const ASK_WHY = {
  blocks: 'Effort is the nearest thing the Lab can change today.', h1: 'More thinking should find more files.', h0: 'If effort does nothing, nothing differs.',
  min_difference: 'Five points is worth a change.', tickets: 'Twenty tickets give a fair look.', budget: 'It covers both sides on every ticket.',
}

/** One question to the Lab (docs/api/1462-lab-ask), in the state and with the answer the test names. */
export function labAsk(kind: 'running' | 'draft' | 'missing' | 'cannot' | 'failed' | 'cancelled' | 'unholdable', over: Partial<LabAsk> = {}): LabAsk {
  const base: LabAsk = {
    id: 'a1b2c3', state: 'done', question: 'Do brain notes help the Planner?', started: '2026-12-25T10:00:00+00:00', finished: '2026-12-25T10:01:00+00:00', cost_usd: 0.04, max_usd: 0.5,
    result: null, code: null, error: '',
  }
  const answer = (r: Partial<LabAskResult>): LabAskResult => ({
    answer: 'draft', plan: ASK_PLAN, sides: ASK_PLAN.change as unknown as LabAskResult['sides'], why: ASK_WHY, before: labBefore(), warnings: [], missing: null, ticket: null, reason: '', explore_note: '', ...r,
  })
  switch (kind) {
    case 'running': return { ...base, state: 'running', finished: null, cost_usd: 0, ...over }
    case 'draft': return { ...base, result: answer({}), ...over }
    case 'unholdable': return { ...base, result: answer({ plan: { ...ASK_PLAN, change: { field: 'planner_model_effort', a: { model: 'claude-sonnet-5-5', effort: 'medium' }, b: { model: 'claude-opus-5-6', effort: 'high' } } }, sides: { a: { model: 'claude-sonnet-5-5', effort: 'medium' }, b: { model: 'claude-opus-5-6', effort: 'high' } } }), ...over }
    case 'missing': return {
      ...base,
      result: answer({
        answer: 'missing_block', missing: { block: 'Brain notes on or off', why: 'The Lab cannot yet switch the brain notes on or off for the Planner, so the two sides could not differ in just that.' },
        ticket: { title: 'Lab block: Brain notes on or off', body: 'The Lab could not test a question with today\'s blocks.\n\n**Question:** Do brain notes help the Planner?\n\n**Missing block:** Brain notes on or off\n\n**Why it is needed:** The two sides must differ in only the brain notes.' },
      }),
      ...over,
    }
    case 'cannot': return {
      ...base, question: 'Is the code nicer to read?',
      result: answer({ answer: 'cannot_test', plan: null, sides: null, why: {}, before: null, reason: 'Whether the code is nice to read is a matter of taste: it cannot be counted or repeated.', explore_note: 'An Explore may help: an agent would work freely on old tickets and hand over drafts. It cannot run yet, so there is nothing to start.' }),
      ...over,
    }
    case 'failed': return { ...base, state: 'failed', result: null, code: 'draft_refused', cost_usd: 0.09, error: 'error: the agent\'s draft was refused twice: tickets must be a whole number from 10 to 60; $0.09 was spent (it counts in no experiment\'s budget). next: ask again in other words, or write the plan by hand: mifal lab new --template', ...over }
    case 'cancelled': return { ...base, state: 'cancelled', result: null, code: 'cancelled', cost_usd: 0.02, error: 'error: the question was cancelled. next: ask again when you are ready', ...over }
  }
}
