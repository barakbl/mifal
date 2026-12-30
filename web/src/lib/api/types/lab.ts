// The Lab's list (docs/lab.md, docs/api/1385-lab-experiments and 1418-lab-list-facts). Verdicts, estimates and counts come from the
// server: the page shows them and never computes them.

export type LabState = 'draft' | 'waiting' | 'running' | 'paused' | 'counted' | 'decided' | 'stopped'
export type LabVerdict = 'clear' | 'leaning' | 'no_difference_seen' | 'worse' | 'not_proven'
export type LabPauseCode = '' | 'usage_limit' | 'ticket' | 'hours' | 'experiment' | 'budget' | 'no_runner' | 'docker' | 'error'

/** Counts only, for a running or paused Trial of the Planner; null for every other experiment. */
/** `to_come` is the tickets that still count and are not done: a reserve ticket that replaced a left-out one is in it. */
export interface LabProgress { tickets: number; counted: number; left_out: number; to_come: number }

/** A row of the list: the experiment, the money booked so far and, while it runs, the tickets done. */
export interface LabListItem {
  id: number
  repo: string
  mode: 'trial' | 'explore'
  state: LabState
  version: number
  /** the experiment this one is the next version of */
  previous_id: number | null
  /** when the owner signed; null before */
  locked_at: string | null
  /** the experiment this one repeats */
  replicates: number | null
  question: string
  verdict: LabVerdict | null
  /** the server's result; the page reads only `leans` (set when lower is better) or else the sign of `mean_difference` to say which side a leaning verdict leans to */
  result: { mean_difference?: number | null; leans?: 'a' | 'b' | null; [k: string]: unknown } | null
  budget_usd: number | null
  pause_code: LabPauseCode
  pause_reason: string
  self_check: string
  no_wait: boolean
  created: string
  updated: string
  spent_usd: number
  progress: LabProgress | null
}

/** One side of a result: tickets counted, the money of the whole side, and the means over the counted tickets (lab_trial._result). */
export interface LabResultSide {
  tickets?: number
  cost_usd?: number
  mean_cost_usd?: number
  minutes?: number
  mean_minutes?: number
  mean_file_match?: number
  /** #1460: the average of the main measure, only when it is not file match */
  mean_measure?: number
  [k: string]: unknown
}

/** The mean file match of both sides next to a cost, time or turns verdict (#1461). `text` says when the cheaper side was worse at it. */
export interface LabFileMatchCheck { a: number; b: number; cheaper: 'a' | 'b' | null; text: string | null }

/** The server's result of an ended Trial. A Trial with no ticket measured on both sides has only `verdict`, `reason`, `n: 0`, `limit_note` and `left_out`. */
export interface LabResult {
  verdict: LabVerdict
  reason: string
  n: number
  stopped_early?: boolean
  counts?: { n: number; b_better: number; a_better: number; equal: number; text: string }
  mean_difference?: number | null
  low?: number | null
  high?: number | null
  /** which side a leaning verdict leans to; sent only when lower is better (#1460), as the sign of the difference no longer says it */
  leans?: 'a' | 'b' | null
  sides?: { a: LabResultSide; b: LabResultSide }
  left_out?: { ticket: number; reason: string }[]
  limit_note?: string
  self_check?: string | null
  /** #1461: for a measure of cost, minutes or turns: the file match of both sides, and a sentence when the cheaper side was worse */
  file_match_check?: LabFileMatchCheck | null
  [k: string]: unknown
}

export interface LabEvent { at: string; kind: string; from_state: string; to_state: string; who: string; note: string }

export interface LabCount {
  counted: number
  with_difference: number
  expected_false: number
  text: string
  /** the Trials counted and the false results to expect by chance, in plain words; empty when no Trial was counted */
  chance_text: string
}

export interface LabList { items: LabListItem[]; count: LabCount }

/** One side of a Trial of the Planner with the defaults filled in (#1419); the pinned one once the tickets are picked. */
export interface LabSide { model: string | null; effort: string | null; [setting: string]: string | number | boolean | null }
export interface LabSides { a: LabSide; b: LabSide }

export interface LabEstimateSide { basis: 'history' | 'price_ratio' | 'none'; usd: number | null; minutes: number | null; samples: number }
/** What a Trial will cost and take, and where the figure comes from; the page shows it and never works it out. */
export interface LabEstimate { usd: number | null; hours: number | null; sides: { a: LabEstimateSide; b: LabEstimateSide }; text: string }

export type LabDecision = 'adopted' | 'rejected' | 'new_experiment'
export type LabOutcome = 'better' | 'worse' | 'equal'

/** One ticket of an ended Trial (#1422): the file match of each side and how B stands against A, or why it was left out. */
export interface LabTicketRow { ticket: number; title: string; a: number | null; b: number | null; outcome: LabOutcome | null; left_out: string | null }

/** The averages of a stopped Trial over its counted tickets; it has no result to read them from. */
export interface LabStoppedSide { tickets: number; mean_file_match?: number | null; mean_cost_usd?: number | null; mean_minutes?: number | null; cost_usd?: number | null; mean_measure?: number | null; mean_seconds?: number | null }
export interface LabStoppedSides { a: LabStoppedSide; b: LabStoppedSide }

/** One side of a ticket's plans; `hit` are the planned files that the merged change touched. */
export interface LabTicketSide {
  model: string | null
  effort: string | null
  plan_md: string
  files: string[]
  hit: string[]
  file_match: number
  cost_usd: number
  minutes: number
  error: string
  /** #1460: what the main measure says for this side, only when it is not file match */
  value?: number | null
  /** #1465, a bring-your-own test: what one command did in one case (the plan fields above are then empty) */
  exit_code?: number | null
  score?: number | null
  stdout?: string | null
  stderr?: string | null
  seconds?: number | null
  [k: string]: unknown
}

/** #1465: the plan of a bring-your-own test (`step: own`). The commands are `change.a` and `change.b`. */
export interface LabOwn {
  commit: string | null
  cases: string[] | { repeat: number }
  score: string
  unit: string
  better: 'higher' | 'lower'
  time_limit_s: number
  /** the cases `mifal lab check` tried: not used in the Trial */
  checked: string[]
}

/** Both plans of one ticket (GET .../tickets/<n>), only after the experiment has ended. */
export interface LabTicketPlans {
  ticket: number
  /** #1465: the name of the case of a bring-your-own test */
  case?: string | null
  first: 'a' | 'b'
  left_out: string | null
  merged_files: string[]
  a: LabTicketSide | null
  b: LabTicketSide | null
}

export interface LabChange { field?: string; a?: unknown; b?: unknown; [k: string]: unknown }

/** One experiment with its whole plan (docs/api/1385-lab-experiments, 1419-lab-detail-sides). */
export interface LabExperimentDetail extends Omit<LabListItem, 'spent_usd' | 'result'> {
  result: LabResult | null
  stop_reason: string
  plan_hash: string
  source: string
  background: string
  background_refs: string[]
  h1: string
  h0: string
  other_explanations: string
  change: LabChange | null
  step: string
  main_measure: string
  side_measures: string[]
  min_difference: number | null
  tickets: number | null
  looks: number[]
  /** #1465: the plan of a bring-your-own test; null (or absent) for every other experiment */
  own?: LabOwn | null
  budget: { limit_usd: number; spent_usd: number; held_usd: number; left_usd: number } | null
  /** the jobs by state; the page reads only the status and the most a job may cost */
  jobs: { items: { status: 'open' | 'running' | 'done' | 'failed'; max_usd: number }[] }
  estimate: LabEstimate | null
  sides: LabSides | null
  /** the limit of the measure, always (docs/lab.md "The measure") */
  limit_note?: string | null
  /** #1460: the unit and the direction of the main measure; absent or null reads as file match (a fraction, higher is better) */
  measure?: LabMeasureRef | null
  events?: LabEvent[]
  /** the plan fields a draft still lacks, by the rule of submit */
  missing: string[]
  decision: LabDecision | null
  decision_note: string
  /** #1422: the tickets of a counted, decided or stopped Trial of the Planner (counted first, then left out); null otherwise */
  ticket_rows: LabTicketRow[] | null
  /** #1422: the averages of a stopped Trial that counted a ticket; null otherwise */
  stopped_sides: LabStoppedSides | null
  /** #1461: a stopped Trial of cost, minutes or turns: the file match of both sides (a result carries its own) */
  file_match_check?: LabFileMatchCheck | null
  /** #1462: a complete draft: what it costs, the chance of finding the difference, the Trials so far and an earlier experiment with the same blocks; null otherwise */
  before?: LabBefore | null
}

/** #1462: what the owner sees in one place before a draft goes to approval. Every word comes from the server. */
export interface LabBefore {
  estimate: LabEstimate | null
  budget_usd: number | null
  /** 0 to 1, or null with the reason in `power_text` */
  power: number | null
  power_text: string
  count: LabCount
  trials_text: string
  earlier: { id: number; state: string; verdict: string | null; question: string; text: string } | null
}

export type LabWhyKey = 'blocks' | 'h1' | 'h0' | 'min_difference' | 'tickets' | 'budget'

/** #1462: the answer of the Lab to a question in plain words (docs/api/1462-lab-ask). */
export interface LabAskResult {
  answer: 'draft' | 'missing_block' | 'cannot_test'
  /** the checked plan, every field of `POST /lab/experiments`; null for `cannot_test` */
  plan: Record<string, unknown> | null
  sides: LabSides | null
  why: Partial<Record<LabWhyKey, string>>
  before: LabBefore | null
  warnings: string[]
  missing: { block: string; why: string } | null
  ticket: { title: string; body: string } | null
  reason: string
  explore_note: string
}

export interface LabAsk {
  id: string
  state: 'running' | 'done' | 'failed' | 'cancelled'
  question: string
  started: string
  finished: string | null
  cost_usd: number
  max_usd: number
  result: LabAskResult | null
  code: 'agent_failed' | 'draft_refused' | 'cost_limit' | 'usage_limit' | 'cancelled' | null
  /** the `error: ... next: ...` line of a question that did not end with an answer */
  error: string
}

/** The answer of a decision: the experiment as it is now, and any warnings. */
export interface LabDecided extends LabExperimentDetail { warnings: string[] }

/** The unit and the direction of a measure (#1460): `lower` means the smaller number is the better one. */
export interface LabMeasureRef { id: string; name: string; unit: string; direction: 'higher' | 'lower' }

/** The catalog of Lab blocks (docs/lab.md "Blocks", docs/api/1460-lab-blocks): what can be replayed, changed and counted. */
export interface LabBlockValue { value: string; label: string }
export interface LabBlockChange {
  id: string
  step: string
  name: string
  sentence: string
  type: 'choice' | 'number' | 'text' | 'on_off'
  values: LabBlockValue[]
  /** other values than the listed ones are accepted too (a model id) */
  open: boolean
  /** the changes this one makes at once */
  combines: string[]
}
export interface LabBlockMeasure extends LabMeasureRef { step: string; sentence: string; spread: number | null; limit_note: string }
/** #1461: a number the Trial stores for each side; a measure can divide one by another (`cost_usd/hits`). */
export type LabNumber = LabMeasureRef
export interface LabBlocks { steps: { id: string; name: string; sentence: string }[]; changes: LabBlockChange[]; measures: LabBlockMeasure[]; numbers: LabNumber[] }
