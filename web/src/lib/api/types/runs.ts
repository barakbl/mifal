import type { FixProof } from './merge'
import type { BaselineRef, CheckKind, CheckSource, RepairRecord, RetroRecord, SetupRecord, StepFailureCategory, StepNodeType } from './knowledge'
import type { LaneStep } from './lane-steps'
import type { VerifyInfo } from './prod'
import type { CoderTip, ModelChange, DecisionChange, EffectiveRisk, ExploreResult, ResearchAgentRecord, Risk, StepReview, WebHostRequest } from './review'
import type { RuntimeLimits } from './runtime'
import type { Effort, Outcome } from './workflow'

// =====================================================================================
// Phase 2: runtime. Mirrors the "phase 2" section of server/src/mifal/schemas.py.
// Timestamps are ISO 8601 UTC strings.
// =====================================================================================

/** phase 5: `waiting` = parked at a User review node (answer → queued again) */
export type RunStatus = 'queued' | 'running' | 'waiting' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted'
export type StepStatus =
  | 'pending' | 'running' | 'waiting' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted' | 'skipped'
/** 'review' = a rerun of only the reviews on the PR branch (docs/phase2.md) */
export type RunKind = 'issue' | 'feedback' | 'explore' | 'review' | 'verify' | 'umbrella'
export type Verdict = 'approve' | 'request_changes'
export type FindingSeverity = 'blocking' | 'should_fix' | 'nice_to_have'
export type AgentRole = 'planner' | 'coder' | 'reviewer' | 'explorer' | 'researcher' | 'repairer' | 'retro' | 'checker' | 'librarian' | 'orchestrator' | 'manager' | 'challenger'
export type RuntimeState = 'running' | 'paused' | 'external' | 'stopped'

export const TICKET_RE = /^(explore|[0-9]{1,9})$/

export interface TokenUsage {
  input: number
  output: number
  cache_read: number
  cache_write: number
}

/** reason: retries_exhausted | step_error | cancelled | no_changes | git_error | github_error | interrupted |
 * invalid_workflow | invalid_output | limit:agent_timeout | limit:agent_turns | limit:check_timeout |
 * limit:run_cost | limit:run_duration (open set) */
export interface RunError {
  reason: string
  message: string
  step: string | null
}

export interface IssueRef { number: number; title: string; url: string }
export interface PrRef { number: number; url: string; state?: 'open' | 'closed' | 'merged' | null; merged_at?: string | null }
export interface RunRef { ticket: string; seq: number; from_step: string | null }
export interface FeedbackRef { kind?: 'review' | 'conflict' | 'verify' | 'checks' | 'sendback'; pr_number: number; review_id: number; reviewer: string; submitted_at: string }

export interface StepFiles {
  prompt: string | null
  trace: string | null
  output: string | null
  verdict: string | null
  diff: string | null
  result: string | null
  stdout: string | null
  stderr: string | null
  /** phase 5 */
  planner?: string | null
  research?: string | null
  review?: string | null
  /** smoke.json of a smoke step */
  smoke?: string | null
}

/** issue #249: the Coder's handover, and where a reviewer should look first */
export interface Handoff { deviations: string[]; unsure: string[]; decision_changes?: DecisionChange[] }
export interface TestChange { path: string; status: 'D' | 'R'; old_path: string | null }
export interface RoundNotes { round: number; step: string; deviations: string[]; unsure: string[]; deviation_affects?: Record<string, string>; stubs?: { file: string; line?: number | null; waits_on: number; what: string; requirement?: string | null }[] }
export interface WhereToLook {
  /** files changed that the plan's `files` does not cover; null = the plan named no files */
  outside_plan: string[] | null
  shared: string[]
  tests_removed: TestChange[]
  rounds: RoundNotes[]
  /** the Coder step whose Diff tab the file links open */
  diff_step: string | null
  /** file -> the latest Coder step whose Diff tab shows it */
  file_steps?: Record<string, string>
}

export interface StepRecord {
  schema_version: 1
  id: string // "04-coder"
  index: number
  node_id: string
  node_type: StepNodeType
  node_name: string
  agent: string | null
  check_id: number | null
  check_path: string | null
  /** phase 6 */
  check_kind?: CheckKind | null
  /** #393 GitHub CI step: the pushed commit and the PR head GitHub reported; [checks done, total]; re-ran; known flaky failures */
  ci_heads?: string[]
  ci_checks?: number[]
  ci_reran?: boolean
  ci_flaky?: string[]
  ci_early?: boolean
  check_source?: CheckSource | null
  failure_category?: StepFailureCategory | null
  baseline?: BaselineRef | null
  /** #472: set while the step waits for its failed tests to run on the base commit */
  waiting_on?: WaitingOn | null
  /** test check compared with the base test by test (#242): new failures / ones the base already has */
  new_failed_tests?: string[]
  base_failed_tests?: string[]
  /** test files this check skipped because the Coder's pytest run passed them on this exact code (#395) */
  reused_tests?: { file: string; session: number; tree: string }[]
  /** #1472: the wall around the step's programs, and how many tries it blocked (on) or would have blocked (report) */
  wall_mode?: 'report' | 'on' | null
  wall_blocked?: number | null
  repair?: RepairRecord | null
  role: AgentRole | null
  model: string | null
  effort?: Effort | null
  status: StepStatus
  outcome: Outcome | null
  attempt: number
  max_attempts: number | null
  via_edge: string | null
  parents: string[]
  group: string | null
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  cost_usd: number
  tokens: TokenUsage
  num_turns: number | null
  summary: string
  verdict: Verdict | null
  findings: FindingCounts | null // reviewer steps
  commit: string | null
  /** issue #249: a Coder step's handover (absent or null = it gave none) */
  handoff?: Handoff | null
  check_run_id: number | null
  error: RunError | null
  files: StepFiles
  /** phase 5 */
  risk?: Risk | null
  agents?: ResearchAgentRecord[]
  review?: StepReview | null
  /** issue #25: reviewer steps still shallow after the retry, and what the trace showed */
  shallow?: boolean
  depth?: ReviewDepth | null
  /** issue #213: a reviewer skipped because its earlier approval was kept (the round it approved in) */
  approved_round?: number | null
}

export interface ReviewDepth {
  tool_calls: number
  files_outside: string[]
  files_in_diff: string[]
  changed_lines: number
  shallow: boolean
}

export interface Activation { node_id: string; via_edge: string | null; parents: string[]; group: string | null }
export interface JoinState { arrived: string[] }

/** #1308: the effort tip's decision, kept in run.json */
/** #1350: what the Planner's model tip decided for the Coder (`run.json` `tip_model`) */
export interface TipModelRecord { mode: 'off' | 'on' | 'compare'; hard: boolean; group: 'opus' | 'sonnet' | 'easy'; own_setting?: boolean; from: string | null; to: string | null; reason: string }
/** #1382: what the stronger Planner setting decided for the Planner (`run.json` `planner_boost`) */
export interface PlannerBoostRecord { mode: 'on' | 'compare'; group: 'boosted' | 'stays' | 'own_setting'; from: { model: string | null; effort: string | null }; to: { model: string | null; effort: string | null }; reason: string }
export interface TipEffortRecord { mode: 'on' | 'compare'; hard: boolean; group: 'high' | 'medium' | 'easy' | 'low'; own_setting?: boolean | null; from: string | null; to: string | null; reason: string }

/** #1405: the limit of a long agent step and its extensions (the card, the run page, the API) */
export interface StepTimeView {
  step_id: string
  node_name: string
  base_s: number
  extra_s: number
  extensions: number
  max_extensions: number
  /** a question is open while the agent keeps working */
  asking: boolean
  /** the run waits at its "More time" question */
  waiting: boolean
}

export interface StepTimeAnswer { choice: 'extend' | 'stop'; minutes?: number | null; step_id?: string | null }

export interface RunRecord {
  schema_version: 1
  ticket: string
  seq: number
  kind: RunKind
  status: RunStatus
  /** #1405: per agent node, the time of its step (the count of extensions, the open question) */
  /** #1583: the steps of a lane's ticket, in order (empty for any other ticket) */
  lane_steps?: LaneStep[]
  step_time?: Record<string, { step_id: string; base_s: number; limit_s: number; extra_s: number; extensions: number; ask: { asked_at: string; until: string; reason: string } | null }>
  /** phase 4: null for explore runs */
  workflow_id: string | null
  workflow_version: number | null
  issue: IssueRef | null
  branch: string | null
  base_branch: string | null
  base_sha: string | null
  worktree: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  /** how Claude billed the run; null/absent = unknown (shown like credits). `cost_usd` is then the API-equivalent price */
  billing?: 'api' | 'subscription' | null
  cost_usd: number
  tokens: TokenUsage
  steps: StepRecord[]
  active: string[]
  /** phase 5: latest planner risk; the User review step the run is parked at */
  risk?: Risk | null
  risk_effective?: EffectiveRisk | null
  /** #827: the Planner's model and effort advice for the Coder */
  coder_tip?: CoderTip | null
  /** #1308: what the effort tip decided for the Coder (only when the setting was on) */
  tip_effort?: TipEffortRecord | null
  tip_model?: TipModelRecord | null
  /** #1382: what the stronger Planner setting decided for the Planner (none when it was off) */
  planner_boost?: PlannerBoostRecord | null
  /** #832: the owner's changes of the Coder's model and effort */
  model_changes?: ModelChange[]
  waiting_step?: string | null
  /** #398: `usage_limit` = paused for the Claude usage limit, resumes at `wait_until` */
  /** #693: a refactor ticket whose area net is ready: the net folder may not change for this run */
  net_frozen?: boolean
  wait_reason?: 'usage_limit' | null
  wait_until?: string | null
  /** #713: the hosts agents asked for, and the ones allowed (`web_hosts`) or denied for this run */
  web_requests?: WebHostRequest[]
  web_hosts?: string[]
  web_denied?: string[]
  /** phase 5: finished waits at User reviews and the start of the current wait; duration_ms excludes both */
  waited_ms?: number
  waiting_since?: string | null
  /** #940: notes for the owner, e.g. a design ticket on a workflow with no Spec review */
  warnings?: string[]
  frontier: Activation[]
  joins: Record<string, JoinState>
  retries: Record<string, number>
  labels: string[]
  error: RunError | null
  pr: PrRef | null
  status_comment_id: number | null
  resume_of: RunRef | null
  feedback: FeedbackRef | null
  explore: ExploreResult | null
  limits: RuntimeLimits
  /** phase 6 */
  explore_mode?: 'full' | 'verify' | null
  setup?: SetupRecord | null
  repairs?: Record<string, number>
  retro?: RetroRecord | null
  /** `verify` runs only (docs/prod.md) */
  verify?: VerifyInfo | null
  /** issue #249: absent or null in old records (no block is shown) */
  where_to_look?: WhereToLook | null
  /** A flaky-fix ticket: did the run prove the fix (docs/flaky-tests.md, "Fix not proven")? Absent: not checked. */
  fix_proof?: FixProof | null
  fix_proof_rounds?: number
}

export type RunEventType =
  | 'run.created' | 'run.started' | 'run.resumed' | 'run.finished' | 'step.started' | 'step.finished'
  | 'label.added' | 'label.removed' | 'comment.created' | 'comment.updated' | 'pr.opened' | 'pr.replied'
  | 'git.commit' | 'git.push' | 'limit.hit' | 'error' | 'warning' | 'info'
  | 'stack.restacked' | 'stack.retargeted' | 'stack.paused' | 'stack.resumed'
  | 'usage_limit.hit' | 'usage_limit.paused' | 'usage_limit.resumed'
  | 'label.request' | 'label.reverted' | 'model.changed' | 'model.applied'
  | 'inspector.note' | 'inspector.note_hidden' | 'umbrella.log' | 'run.held' | 'run.released'
/** stacked umbrellas: why a stacked run is paused ("Blocker #N failed") */
export interface StackHold {
  /** `stack`: a blocker failed; `inspector`: the umbrella inspector's pause, approved by the owner (#829); `lane`: the lane waits for
   *  another lane that changes the same file (#1584). Missing = `stack`. */
  kind?: 'stack' | 'inspector' | 'lane'
  blocker: number
  reason: string
  since: string
  umbrella?: number | null
  suggestion?: string | null
}
/** stacked umbrellas: the state chip of one sub-ticket */
export type StackState =
  | 'queued' | 'waiting_blocker' | 'waiting_slot' | 'coding' | 'in_review' | 'restacking' | 'ready_to_merge' | 'in_branch' | 'merged'
  | 'paused' | 'closed_not_planned' | 'in_lane'
/** one sub-ticket of an umbrella; `blocked_by` are its sibling blockers (the first is its parent in the stack tree) */
export interface SubTicket {
  number: number
  title: string
  url: string
  state: 'open' | 'closed'
  stack_state: StackState
  blocked_by: number[]
  stack_on: number | null
  run_seq: number | null
  pr: number | null
  stack_hold: StackHold | null
}
/** a run next to this one in a stack (the run page strip) */
export interface StackRef {
  number: number
  title: string
  url: string
  state: 'open' | 'closed'
  stack_state: StackState
  run_seq: number | null
}
export interface RunStack { on: StackRef | null; above: StackRef[] }
export interface RunEvent {
  ts: string
  type: RunEventType
  message: string
  data: Record<string, unknown>
  /** unique entry id (absent in files written before ids existed) */
  id?: string | null
  /** related entries as `kind:id` references */
  refs?: string[]
}

/** Per-severity finding counts of a reviewer step. */
export interface FindingCounts { blocking: number; should_fix: number; nice_to_have: number }

/** `data` of a `result` trace entry: every runner writes exactly these keys. */
export interface TraceResultData {
  subtype: string
  is_error: boolean
  cost_usd: number
  usage: TokenUsage
  num_turns: number | null
  duration_ms: number | null
  stop_reason: string | null
  terminal_reason: string | null
  session_id: string | null
}

export type TraceKind = 'prompt' | 'text' | 'thinking' | 'tool_use' | 'tool_result' | 'system' | 'result' | 'error' | 'limit'
export interface TraceEntry {
  seq: number
  ts: string
  kind: TraceKind
  text: string | null
  tool: string | null
  tool_use_id: string | null
  input: Record<string, unknown> | null
  is_error: boolean | null
  truncated: boolean
  blob: string | null
  bytes: number | null
  data: Record<string, unknown> | null
  /** unique entry id (absent in files written before ids existed) */
  id?: string | null
  /** related entries as `kind:id` references (a tool_result points at its tool_use) */
  refs?: string[] | null
}

/** #303: the live state of a running test step (in memory on the server, sent as `progress` events, never stored) */
/** #472: what a running step waits for; `ahead` set = the baseline run itself waits for a test slot */
export interface WaitingOn {
  kind: 'baseline' | 'slot' | 'main'
  sha: string
  since: string
  ahead?: number | null
  done?: number | null
  total?: number | null
  failed?: number | null
}

export interface StepProgressData {
  state: 'waiting' | 'running'
  /** waiting: checks of this mifal waiting before this one */
  ahead: number | null
  phase: string | null
  total: number | null
  done: number
  failed: number
  current: string | null
  failures: string[]
  updated_at: string | null
  /** false: the runner reports no counts; show the time bar */
  has_counts: boolean
  /** when the check slot was taken (the wait is left out of the time) */
  running_since: string | null
  /** when `done` or `failed` last changed */
  last_move_at: string | null
}

/** run as one: the state of an integrated umbrella's final PR */
export type FinalPrState = 'waiting_ci' | 'ci_failed' | 'needs_review' | 'merging' | 'merged' | 'stuck' | 'closed'
/** run as one: the final PR of an integrated umbrella; the CI counts are null until known */
export interface FinalPr {
  number: number
  url?: string | null
  state: FinalPrState
  ci_done?: number | null
  ci_total?: number | null
  branch?: string | null
}
