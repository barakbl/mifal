import type { CheckResult } from './agents'
import type { BaseHealth, MergeOutcomeKind } from './merge'
import type { ProdVerifyMode, VerifyInfo } from './prod'
import type { EffectiveRisk, ReviewKind, Risk } from './review'
import type { CardSuggestion } from './inspector'
import type { FinalPr, IssueRef, PrRef, RunError, RunKind, RunStatus, StackHold, StepProgressData, StepStatus, StepTimeView, SubTicket, Verdict } from './runs'
import type { WrittenBy } from './owner'
import type { RuntimeStatus } from './runtime'
import type { Effort, NodeType } from './workflow'

export interface CheckRunResult extends CheckResult {
  exit_code: number | null
  duration_ms: number
  error: string | null
}

export interface RunSummary {
  ticket: string
  seq: number
  kind: RunKind
  status: RunStatus
  workflow_id: string | null
  workflow_version: number | null
  issue: IssueRef | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  cost_usd: number
  error: RunError | null
  pr: PrRef | null
  current: string[]
  /** phase 5 */
  risk?: Risk | null
  waiting_step?: string | null
  waited_ms?: number
  /** `verify` runs: the commit, release and prod link */
  verify?: VerifyInfo | null
  /** stacked umbrellas: the sub-ticket this run is stacked on, and the hold while its blocker failed */
  stack_on?: number | null
  stack_hold?: StackHold | null
  /** #1405: the limit of a long step, with its extensions, while it runs, asks or waits */
  step_time?: StepTimeView | null
}

/** phase 5: 'review' = every User review node of the workflow in one column */
export type BoardColumnKind = 'backlog' | 'ready' | 'node' | 'group' | 'review' | 'done' | 'sandbox' | 'deploying' | 'verifying' | 'verified' | 'failed'
export interface BoardColumn {
  id: string // "backlog" | "ready" | "node:<id>" | "group:<join id>" | "review" | "done" | "failed"
  kind: BoardColumnKind
  title: string
  node_ids: string[]
  node_type: NodeType | null
  count: number
}

export interface BranchStatus { node_id: string; name: string; status: StepStatus; verdict: Verdict | null }

/** phase 5: the User review a card waits at (answered = waiting for the run to continue: "Resuming…") */
export interface CardReview {
  step_id: string
  node_name: string
  kind: ReviewKind
  since: string | null
  questions: number
  answered: boolean
  comment_url: string | null
  /** kind no_change (#1243): the Coder's own reason for changing nothing */
  coder_says?: string
  /** kind not_done (#710): why the run looks unfinished */
  reasons?: string[]
  nothing_fixed?: boolean
  /** kind questions: why Net first failed before the Planner asked */
  net_first?: string | null
}

export interface CardRun {
  ticket: string
  seq: number
  kind: RunKind
  status: RunStatus
  current: string[]
  started_at: string | null
  duration_ms: number | null
  cost_usd: number
  attempt_label: string | null
  /** #393: "Waiting for CI, 3 of 8" while a GitHub CI step runs */
  ci?: string | null
  branches: BranchStatus[]
  error: RunError | null
  pr: PrRef | null
  /** phase 5 */
  risk?: Risk | null
  risk_effective?: EffectiveRisk | null
  review?: CardReview | null
  /** excluded from live elapsed time (started_at → now − waited_ms) */
  waited_ms?: number
  /** research step running: [agents finished, total] */
  research?: [number, number] | null
  /** stacked umbrellas: the sub-ticket this run is stacked on, and the hold while its blocker failed */
  stack_on?: number | null
  stack_hold?: StackHold | null
  /** #303: live state of the running test step */
  progress?: StepProgressData | null
  /** #1405: the limit of a long step, with its extensions */
  step_time?: StepTimeView | null
}

/** An open issue blocking another one (GitHub "blocked by"; may live in another repo). */
export interface BlockerRef {
  repo: string
  number: number
  state: 'open' | 'closed'
  url: string
  title: string
}

export interface BoardCard {
  number: number
  title: string
  url: string
  state: 'open' | 'closed'
  labels: string[]
  author: string | null
  /** set when another author than the owner wrote it (docs/security.md) */
  written_by?: WrittenBy | null
  /** its start label is on, but another author wrote it and the owner has not said OK yet */
  awaiting_ok?: boolean
  assignees: string[]
  created_at: string
  updated_at: string
  column: string
  queue_pos: number | null
  /** a flaky-test fix: waits behind every other Ready task */
  low_priority?: boolean
  run: CardRun | null
  /** #832: the ticket's own Coder model family and effort (null = Default) */
  model_override?: 'sonnet' | 'opus' | null
  effort_override?: Effort | null
  feedback_pending: boolean
  /** phase 4: claiming workflow (null = unclaimed) */
  workflow_id: string | null
  /** bare trigger label, no workflow could be chosen */
  needs_workflow: boolean
  /** open blockers (GitHub "blocked by") */
  blocked_by?: BlockerRef[]
  /** its queued run is held back by them */
  blocked_waiting?: boolean
  /** A blocked by B and B by A, both open */
  dependency_loop?: boolean
  /** open tickets in flight that overlap this one (#206): the "overlaps #N" badge */
  overlaps?: number[]
  /** merge manager: a person marked the task reviewed */
  merge_reviewed?: boolean
  /** merge manager: outcome of its last check of this card's PR */
  merge_state?: MergeOutcomeKind | null
  /** merge stage: what it is doing, or why it failed (shown next to the merge badge) */
  merge_detail?: string | null
  /** merge line: the step of the card's turn (queued, rebase, resolve, tests, fix, push, ci, merging, paused, stepped_aside, ...) and since when */
  merge_step?: string | null
  merge_step_started_at?: string | null
  /** merge line: 1 = in turn; `merge_line_after` is the issue just ahead of it */
  merge_line_pos?: number | null
  merge_line_after?: number | null
  /** how each finished step of the merge stage ended (done, skipped, failed), by steps-row id */
  merge_steps?: Record<string, 'done' | 'skipped' | 'failed'> | null
  /** the merge waits for the owner's approval of high-risk decisions (autonomy 3) */
  merge_held?: boolean
  /** the Merge column's group: the line, Can't merge yet (`merge_gate` = why) or Merged; null outside the column */
  merge_group?: 'line' | 'blocked' | 'merged' | null
  merge_gate?: string | null
  /** "Adds 34 s of tests": the PR adds more test time than the repo's budget (a warning; the merge is not blocked) */
  test_time_note?: string | null
  /** a failed stage's one-line summary (at most about 140 characters): what the card shows instead of the raw detail */
  merge_summary?: string | null
  /** the run that owns the card's merge stage: a merge-failed card opens it at its Merge section */
  merge_run_seq?: number | null
  /** Prod verify: the card's verify run after the merge (release, prod link, waiting for approval) */
  verify?: CardVerify | null
  /** umbrellas: the issue has sub-issues; it never runs */
  umbrella?: boolean
  /** its sub-tickets were queued by Ready: it shows as in progress */
  tracking?: boolean
  /** closed / all sub-tickets */
  sub_done?: number
  sub_total?: number
  /** the umbrella this issue is a sub-ticket of, and its `mifal:no-stack` label */
  parent?: number | null
  no_stack?: boolean
  /** umbrellas: the sub-tickets in issue order, whether stacking is on for it, and the first stack hold among them */
  sub_tickets?: SubTicket[]
  stack_enabled?: boolean | null
  stack_hold?: StackHold | null
  /** #1489: the merged blocker whose commits this open PR still carries (the card offers "Rebase onto main") */
  carried_from?: number | null
  /** the umbrella inspector suggested pausing or re-planning this ticket and the owner has not decided yet (#829) */
  inspector_suggestion?: CardSuggestion | null
  /** run as one (#830): on an umbrella and its sub-tickets; the umbrella's phase and its branch `mifal/umbrella-N` */
  umbrella_mode?: 'separate' | 'integrated' | null
  umbrella_phase?: string | null
  umbrella_branch?: string | null
  /** a step of a lane (#1582): the lane's ticket builds this ticket and it never runs by itself; null for any other ticket */
  lane?: { ticket: number; step: number; steps: number } | null
  /** run as one, once the final PR exists: the PR, and how many sub-tickets are in the branch (of `branch_total`) */
  final_pr?: FinalPr | null
  branch_done?: number | null
  branch_total?: number | null
  /** only on the card of an open autonomous umbrella (#1535) */
  autonomous?: { promises_met: number | null; promises_total: number | null; your_turn: boolean; on_hold?: boolean; run_seq: number | null } | null
}

export type SandboxHold = 'smoke_failed' | 'cannot_start' | 'crash'
export type SandboxDecisionAction = 'deploy_anyway' | 'deploy_without_sandbox' | 'fix' | 'retry' | 'stop'

/** the sandbox stage of a card's verify run (docs/sandbox.md) */
export interface CardSandbox {
  name: string
  phase: 'up' | 'smoke' | 'down' | 'done'
  hold: SandboxHold | null
  result: 'passed' | 'failed' | 'cannot_start' | null
  reason: string
  without_sandbox: boolean
}

/** the card's Prod verify run (docs/prod.md) */
export interface CardVerify {
  seq: number
  status: RunStatus
  phase: 'sandbox' | 'deploy' | 'smoke' | 'outcome'
  sandbox?: CardSandbox | null
  awaiting_approval: boolean
  release: string
  url: string
  sha: string
  error: RunError | null
  toggle: string | null
  recovery: string | null
  rolled_back_to: string | null
  revert_pr: number | null
  fix_seq: number | null
  /** Deploy all merged: what a waiting card waits for, the tickets of its deploy, "Live since ..." */
  wait_for?: string
  deploy_tickets?: number[]
  live_note?: string
}

export interface Board {
  repo: string | null
  /** only in the answer to a move: what it did besides moving the card ("Queued 3 of 5 sub-tickets") */
  notice?: string | null
  /** phase 4: the workflow this board belongs to and its active version */
  workflow: string | null
  workflow_version: number | null
  columns: BoardColumn[]
  cards: BoardCard[]
  runtime: RuntimeStatus
  synced_at: string | null
  /** where the tests run: `ci` = no Tests node column, CI-merge stage line on the card (#852) */
  tests_in?: 'local' | 'ci'
  /** the merge manager is on (global setting); absent = off */
  merge_enabled?: boolean
  /** the workflow has a Prod verify node, the board's autonomy setting and the global Pause all deploys switch */
  prod_verify?: boolean
  prod_verify_mode?: ProdVerifyMode
  deploys_paused?: boolean
  /** tests quarantined for over 7 days (docs/flaky-tests.md); absent = 0 */
  quarantine_overdue?: number
  /** The base branch's checks (null/absent until read, or with the merge manager off). */
  base_health?: BaseHealth | null
  /** Set only while free disk space is below the limit: nothing starts (#359). */
  disk?: DiskBanner | null
  /** how long the last merge turns took (seconds, oldest first): the merge line's ETA */
  merge_turn_seconds?: number[]
}

export interface DiskBanner {
  free_gb: number
  need_gb: number
  reason: string
}

/** #1489: what `mifal issue rebase` drops and keeps (GET /issues/{n}/stack/rebase) */
export interface RebaseCommit {
  sha: string
  subject: string
}
export interface StackRebasePreview {
  case: 'carried_from_merged' | 'blocker_not_merged' | 'nothing_carried'
  blocker: number | null
  base: string
  branch: string
  dropped: RebaseCommit[]
  kept: RebaseCommit[]
  warnings: string[]
}
export interface StackRebaseResult extends StackRebasePreview {
  changed: boolean
  head: string
  kept_ref: string | null
  resumed_seq: number | null
}
