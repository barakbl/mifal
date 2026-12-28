// Attention list (#238, docs/attention.md): everything that waits for the owner
import type { AttentionChallenger } from './challenger-screens'
import type { LabChange, LabMeasureRef, LabResult, LabVerdict } from './lab'
import type { PlannerQuestion } from './review'

export type AttentionKind =
  | 'question' | 'environment' | 'merge_failed' | 'run_failed' | 'needs_review' | 'brain' | 'prod' | 'setup' | 'base_red' | 'usage_limit' | 'manager' | 'brain_recurring' | 'stub' | 'web_access' | 'umbrella_stuck' | 'umbrella_turn' | 'design_check' | 'author_ok' | 'challenge' | 'challenger_action' | 'tip_compare' | 'more_time' | 'lab' | 'net_result' | 'agents_killed'
export type AttentionAction =
  | 'answer' | 'fix_environment' | 'retry_merge' | 'retry_run' | 'mark_reviewed' | 'approve_brain' | 'fix_deploy'
  | 'fix_setup' | 'rerun_base' | 'check_machine' | 'open_board' | 'wait' | 'manager_apply' | 'stub_orphaned' | 'allow_host' | 'review_challenge' | 'undo_challenger_action' | 'more_time' | 'review_experiment' | 'read_verdict' | 'verify_repo'

/** One button of a `manager` item: a suggestion of the board manager (an index into its decision's options) */
export interface AttentionOption {
  index: number
  label: string
  why: string
  action: string
  recommended: boolean
  /** what it gets right, what it costs, what could bite later (0 to 2 lines each; the UI ticket lays them out) */
  good?: string[]
  bad?: string[]
  ugly?: string[]
  /** the answer text of an `answer` option; "Write my own" starts from it */
  draft?: string | null
  /** the note of a `send_back` option: the review card's note box starts from it */
  note?: string | null
  /** why the option cannot fix the cause; the manager kept it but does not recommend it */
  unable?: string | null
}

/** `manager` items: the owner picked this action for this kind of problem often enough to offer to make it automatic */
export interface AttentionPromotion {
  action: string
  label: string
  kind: string
  count: number
  text: string
}

/** `lab` items (#1424): what the Inbox draws without a Lab request */
export interface AttentionLab {
  experiment_id: number
  question: string
  budget_usd: number | null
  spent_usd: number
  verdict: LabVerdict | null
  result: LabResult | null
  change: LabChange | null
  min_difference: number | null
  /** #1460: the unit and the direction of the main measure; absent or null reads as file match, higher is better */
  measure?: LabMeasureRef | null
}

export interface AttentionItem {
  /** stable while the cause lasts; a new cause is a new id */
  id: string
  kind: AttentionKind
  repo: string
  repo_name: string
  workflow: string | null
  issue_number: number | null
  title: string
  run_seq: number | null
  /** when it started to need the owner */
  since: string | null
  summary: string
  action: AttentionAction
  /** the route in the app */
  link: string
  /** `manager` items: the buttons, and the problem they belong to */
  options?: AttentionOption[]
  problem_key?: string | null
  promotion?: AttentionPromotion | null
  /** `manager` items: the recommended option's forecast, e.g. "Expect within 20 min: the PR's checks start" */
  forecast?: string | null
  /** `manager` items: why the run is stuck (skill, missing_input, not_doable_in_run, environment, disagreement, other) */
  cause?: string | null
  /** `manager` items: "You picked X in N of the last M items of this kind" (computed from the ledger; 3 or more items) */
  usual_choice?: string | null
  /** `manager` items at a "not done" review: the stronger model a send-back is preset with (#1066), else null */
  coder_model?: { model: string | null; effort: string | null } | null
  /** `challenge` and `challenger_action` items (#1203): what the Inbox draws */
  challenger?: AttentionChallenger | null
  /** `lab` items (#1424) */
  lab?: AttentionLab | null
  /** #1474: the questions a run waits with (a `question` item, and the `manager` item that replaces it) */
  questions?: PlannerQuestion[]
}

export interface AttentionCounts {
  total: number
  by_kind: Partial<Record<AttentionKind, number>>
  by_repo: Record<string, number>
}

export interface AttentionList {
  items: AttentionItem[]
  counts: AttentionCounts
}
