// SHARED CONTRACT — mirrors server/src/mifal/schemas.py. See docs/phase1.md §4–5 and docs/phase2.md.
// Do not change without updating the server and the spec.

export type NodeType = 'start' | 'agent' | 'check' | 'join' | 'end' | 'research' | 'review' | 'prod_verify'
/** phase 5 (docs/research-review.md): research / ask (planner), no_changes (coder), answered (review) */
export type Outcome = 'done' | 'pass' | 'fail' | 'research' | 'ask' | 'no_changes' | 'answered' | 'deep'

/**
 * Outcomes each node type can emit. `end` emits nothing.
 * Several edges may share one outcome: they run in parallel (fan-out). A `join` waits for all its incoming branches.
 */
export const NODE_OUTCOMES: Record<NodeType, Outcome[]> = {
  start: ['done'],
  /** which agent outcomes are valid depends on the agent's role: ROLE_OUTCOMES */
  agent: ['done', 'research', 'ask', 'no_changes', 'deep'],
  check: ['pass', 'fail'],
  join: ['pass', 'fail'],
  end: [],
  research: ['done'],
  review: ['answered'],
  /** the After merge section: settings only, no edges */
  prod_verify: [],
}

/** phase 5: agent outcomes by resolved role (planner may research/ask, coder may report no_changes) */
export const ROLE_OUTCOMES: Record<AgentRole, Outcome[]> = {
  planner: ['done', 'research', 'ask', 'deep'],
  coder: ['done', 'no_changes'],
  reviewer: ['done'],
  explorer: ['done'],
  researcher: ['done'],
  /** phase 6: synthetic steps only, never on a node */
  repairer: ['done'],
  retro: ['done'],
  librarian: ['done'],
  orchestrator: ['done'],
}

/** phase 5: reasoning effort (Agent SDK EffortLevel); null = not passed (model default) */
export type Effort = 'low' | 'medium' | 'high' | 'xhigh' | 'max'
export const EFFORTS: Effort[] = ['low', 'medium', 'high', 'xhigh', 'max']
export const RESEARCH_DEFAULT_MODEL = 'claude-opus-5-5'

export interface Position {
  x: number
  y: number
}

interface BaseNode {
  id: string
  name: string
  position: Position
}
export interface StartNode extends BaseNode {
  type: 'start'
  trigger_label: string
  /** node id where PR-feedback runs start (phase 2); null = second agent in flow order */
  feedback_target?: string | null
}
export interface AgentNode extends BaseNode {
  type: 'agent'
  /** filename under .mifal/agents, e.g. "agent-planner.md"; null = not chosen yet (draft) */
  agent: string | null
  model: string | null
  /** phase 5: null = agent frontmatter `effort`, else the default_effort setting, else the model default */
  effort?: Effort | null
  /** issue #26: read-only web access (curl GET, WebFetch); honoured only for reviewers. Absent in old workflows = false */
  allow_curl?: boolean
  /** issue #25: git pathspec globs (e.g. "web/**"); the step is skipped when no changed file matches. null = always */
  paths?: string[] | null
}
export interface CheckNode extends BaseNode {
  type: 'check'
  /** SQLite id from GET /api/checks; null = not chosen yet (draft) */
  check_id: number | null
  /** phase 6: run the repo's check of this kind (profile → generic seed); wins over check_id when set */
  check_kind?: CheckKind | null
}
/** Waits for every incoming branch. pass = all approved, fail = any requested changes. */
export interface JoinNode extends BaseNode {
  type: 'join'
  /** issue #213: keep approvals across fix rounds and take one fix round when nothing is blocking (absent = on) */
  lean_review_rounds?: boolean
}
export interface EndNode extends BaseNode {
  type: 'end'
  final_label: string | null
  /** false: a research end, no push and no PR; the last agent's output becomes the research document */
  deliver?: boolean
}
/** phase 5: a swarm of researcher agents, one per question of the planner step that reached it */
export interface ResearchNode extends BaseNode {
  type: 'research'
  /** optional persona file (role researcher); null = built-in instructions */
  agent: string | null
  model: string | null // default RESEARCH_DEFAULT_MODEL
  effort: Effort | null // default 'high'
  max_agents: number // 1..10, default 10
  max_rounds: number // 1..5, default 2
  allow_curl: boolean // default false
}
/** phase 5: User review. The run waits for a person; the answer continues along `answered`. */
export interface ReviewNode extends BaseNode {
  type: 'review'
  instructions: string | null
}
/** smoke suites a Prod verify node can run; an empty list runs all of them */
export type SmokeSuite = 'api' | 'flows' | 'ticket'
export const SMOKE_SUITES: SmokeSuite[] = ['api', 'flows', 'ticket']
/**
 * Prod verify (docs/prod.md): the "After merge" section. After the merge stage merges a PR, a `verify` run deploys the
 * merged commit and smoke-tests prod. Settings only: it has no edges and sits outside the flow.
 */
export interface ProdVerifyNode extends BaseNode {
  type: 'prod_verify'
  suites: SmokeSuite[]
  /** extra wait after the deploy, before the smoke tests (seconds) */
  wait_s: number
  /** what to do when the verify fails (reserved: the task goes to Failed) */
  on_failure?: string | null
}
export type WorkflowNode = StartNode | AgentNode | CheckNode | JoinNode | EndNode | ResearchNode | ReviewNode | ProdVerifyNode

export interface WorkflowEdge {
  id: string
  source: string
  target: string
  outcome: Outcome
  /** GitHub label applied when the edge is traversed */
  label: string | null
  /** only meaningful on loops (e.g. fail → back to coder) */
  max_retries: number | null
}

export interface AgentSummary {
  file: string // "agent-planner.md"
  name: string // from frontmatter `name`, fallback: derived from filename
  description: string
  model: string | null // frontmatter default model
  /** phase 2: frontmatter `role` (planner | coder | reviewer | explorer); null = inferred */
  role?: string | null
}
export interface AgentDetail extends AgentSummary {
  content: string // full markdown incl. frontmatter
}

export interface CheckSummary {
  id: number
  path: string // relative to .mifal/checks, e.g. "run-tests.sh"
  name: string // filename stem, e.g. "run-tests"
  missing: boolean // registered in DB but file no longer on disk
  created_at: string
}
export interface CheckDetail extends CheckSummary {
  content: string | null // null when missing
}

/** The JSON a check script prints on stdout (runtime phase; defined now). */
export interface CheckResult {
  status: 'pass' | 'fail'
  summary: string
  details: Record<string, unknown>
  /** phase 6: a script may say why it failed */
  category?: FailureCategory | null
}

export interface ApiError {
  detail: string
}

export const FACTORY_NAME_RE = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/

// =====================================================================================
// Phase 2: runtime. Mirrors the "phase 2" section of server/src/mifal/schemas.py.
// Timestamps are ISO 8601 UTC strings.
// =====================================================================================

/** phase 5: `waiting` = parked at a User review node (answer → queued again) */
export type RunStatus = 'queued' | 'running' | 'waiting' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted'
export type StepStatus =
  | 'pending' | 'running' | 'waiting' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted' | 'skipped'
/** 'review' = a rerun of only the reviews on the PR branch (docs/phase2.md) */
export type RunKind = 'issue' | 'feedback' | 'explore' | 'review' | 'verify'
/** per-board autonomy of Prod verify: off = no deploy, ask = a person approves each deploy, auto = deploy at once */
export type ProdVerifyMode = 'off' | 'ask' | 'auto'
/** what a `verify` run deploys and how (RunRecord.verify) */
export interface VerifyInfo {
  sha: string
  pr: number | null
  mode: ProdVerifyMode
  suites: SmokeSuite[]
  wait_s: number
  on_failure: string | null
  awaiting_approval: boolean
  approved_at: string | null
  release: string
  url: string
  phase: 'deploy' | 'smoke' | 'outcome'
  toggle: string | null
  /** failure policy (docs/prod.md): the smoke pass that failed and what was done to prod */
  failed_pass: 'base' | 'feature' | null
  recovery: string | null
  rolled_back_to: string | null
  revert_pr: number | null
  fix_seq: number | null
  manual: boolean
}
export type Verdict = 'approve' | 'request_changes'
export type FindingSeverity = 'blocking' | 'should_fix' | 'nice_to_have'
export type AgentRole = 'planner' | 'coder' | 'reviewer' | 'explorer' | 'researcher' | 'repairer' | 'retro' | 'librarian' | 'orchestrator'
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

// ---- phase 5: planner / research / review (docs/research-review.md) ----
export type RiskLevel = 'low' | 'medium' | 'high'
export type PlannerNext = 'code' | 'research' | 'ask' | 'deep'
/** environment: phase 6 (docs/repo-knowledge.md §6); ticket_changed: the issue's acceptance criteria changed during the run (#205) */
export type ReviewKind = 'questions' | 'verify' | 'approval' | 'environment' | 'ticket_changed' | 'overlap'
export const MAX_PLANNER_QUESTIONS = 10
export interface Risk { level: RiskLevel; note: string }
export interface PlannerOutput {
  plan_md: string
  risk: Risk
  next: PlannerNext
  research_questions: string[]
  questions: string[]
  toggle?: { name: string; reason: string } | null
  migration?: boolean
  migration_reason?: string
}
export interface ResearchSource { title: string; url: string }
export interface ResearchFinding { answer_md: string; sources: ResearchSource[]; confidence: 'low' | 'medium' | 'high' }
export interface ResearchItem { index: number; question: string; finding: ResearchFinding | null }
export interface Overlap { ticket: number; files: string[]; kind: 'same_change' | 'touches_same_code'; note: string }
export interface StepReview {
  kind: ReviewKind
  questions: string[]
  source_step: string | null
  instructions: string | null
  comment_id: number | null
  comment_at: string | null
  answers: string[]
  note: string
  answered_at: string | null
  /** GitHub login; null = answered in mifal */
  answered_by: string | null
  answer_source: 'ui' | 'github' | null
  closed: boolean
  /** link to the review comment on GitHub ("Reply on GitHub instead"); derived by the server when served */
  comment_url: string | null
  /** phase 6 (kind environment): check node id or SETUP_TARGET re-run on answer; diagnosis; env names to allow */
  target?: string | null
  diagnosis_md?: string | null
  env_needed?: string[]
  /** kind ticket_changed: what changed in the issue, as markdown; the answer is one of TICKET_CHANGED_CHOICES */
  change_md?: string
  /** kind overlap (#206): the tickets in flight that already do part of this one; the answer is one of OVERLAP_CHOICES */
  overlaps?: Overlap[]
}
export interface AnswerReviewRequest { answers: string[]; note: string }
export interface CloseReviewRequest { note: string }
export interface ResearchAgentRecord {
  index: number
  question: string
  status: StepStatus
  model: string | null
  effort: Effort | null
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  cost_usd: number
  tokens: TokenUsage
  num_turns: number | null
  summary: string
  error: string | null
  dir: string // "agents/01"
  sources: number
}

export interface Finding {
  severity: FindingSeverity
  summary: string
  file: string | null
  line: number | null
  fix: string | null
  reviewer: string | null
  /** what backs the claim: `path:line`, `cmd → result` or a `tr:<id>` reference */
  evidence?: string[]
}
export interface VerdictOutput {
  verdict: Verdict
  summary: string
  findings: Finding[]
  /** issue #25: repo paths read beyond the diff; absent in verdicts recorded before */
  files_read?: string[]
  /** issue #25: the coder's claims the reviewer verified, with how; absent in older verdicts */
  claims_checked?: string[]
}

export interface ExploreResult {
  /** null in verify mode */
  workflow_id: string | null
  files: string[]
  /** phase 6 */
  profile_status?: ProfileStatus | null
  knowledge_items?: string[]
}

export interface RuntimeLimits {
  agent_timeout_s: number
  agent_max_turns: number
  check_timeout_s: number
  run_max_cost_usd: number
  run_max_duration_s: number
}
export interface RuntimeSettings {
  repo: string | null
  base_branch: string | null
  poll_interval_s: number
  max_concurrent: number
  default_model: string
  default_effort: Effort | null
  limits: RuntimeLimits
  /** phase 6 */
  env_allow?: string[]
  learn_from_runs?: boolean
  /** umbrellas: stack the sub-tickets of an umbrella (default on) */
  stack_umbrellas?: boolean
  /** "Only mifal changes labels": hand edits of mifal labels on GitHub are reverted */
  labels_locked?: boolean
  /** days the worktree of a finished run is kept before the cleanup removes it */
  worktree_keep_days?: number
}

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
  check_source?: CheckSource | null
  failure_category?: StepFailureCategory | null
  baseline?: BaselineRef | null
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

export interface RunRecord {
  schema_version: 1
  ticket: string
  seq: number
  kind: RunKind
  status: RunStatus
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
  waiting_step?: string | null
  /** phase 5: finished waits at User reviews and the start of the current wait; duration_ms excludes both */
  waited_ms?: number
  waiting_since?: string | null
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
}

export type RunEventType =
  | 'run.created' | 'run.started' | 'run.resumed' | 'run.finished' | 'step.started' | 'step.finished'
  | 'label.added' | 'label.removed' | 'comment.created' | 'comment.updated' | 'pr.opened' | 'pr.replied'
  | 'git.commit' | 'git.push' | 'limit.hit' | 'error' | 'info'
  | 'stack.restacked' | 'stack.retargeted' | 'stack.paused' | 'stack.resumed'
  | 'label.request' | 'label.reverted'
/** stacked umbrellas: why a stacked run is paused ("Blocker #N failed") */
export interface StackHold { blocker: number; reason: string; since: string }
/** stacked umbrellas: the state chip of one sub-ticket */
export type StackState =
  | 'queued' | 'waiting_blocker' | 'waiting_slot' | 'coding' | 'in_review' | 'restacking' | 'ready_to_merge' | 'merged'
  | 'paused' | 'closed_not_planned'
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
}

/** phase 5: 'review' = every User review node of the workflow in one column */
export type BoardColumnKind = 'backlog' | 'ready' | 'node' | 'group' | 'review' | 'done' | 'deploying' | 'verifying' | 'verified' | 'failed'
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
  branches: BranchStatus[]
  error: RunError | null
  pr: PrRef | null
  /** phase 5 */
  risk?: Risk | null
  review?: CardReview | null
  /** excluded from live elapsed time (started_at → now − waited_ms) */
  waited_ms?: number
  /** research step running: [agents finished, total] */
  research?: [number, number] | null
  /** stacked umbrellas: the sub-ticket this run is stacked on, and the hold while its blocker failed */
  stack_on?: number | null
  stack_hold?: StackHold | null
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
  assignees: string[]
  created_at: string
  updated_at: string
  column: string
  queue_pos: number | null
  /** a flaky-test fix: waits behind every other Ready task */
  low_priority?: boolean
  run: CardRun | null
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
}

/** the card's Prod verify run (docs/prod.md) */
export interface CardVerify {
  seq: number
  status: RunStatus
  phase: 'deploy' | 'smoke' | 'outcome'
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
}

export type MergeMethod = 'merge' | 'squash' | 'rebase'
export type MergeRule = 'auto' | 'review'
export interface BaseHealth {
  sha: string
  short_sha: string
  branch: string
  state: 'green' | 'running' | 'red' | 'none'
  paused: boolean
  overridden: boolean
  checks_failed: string[]
  run_id: number | null
  run_url: string
}

export type MergeOutcomeKind =
  | 'merged' | 'needs_review' | 'conflict' | 'resolving' | 'checks' | 'pending' | 'blocked' | 'behind' | 'draft' | 'unknown' | 'error' | 'merging' | 'merge_failed' | 'sha_mismatch' | 'train' | 'base_red'
export interface MergeRules {
  method: MergeMethod
  levels: Record<RiskLevel, MergeRule>
  /** GitHub logins whose issues may auto-merge; everyone else's need a review mark. Empty = nothing auto-merges */
  auto_authors: string[]
  /** no longer read: the merge stage always waits for the required GitHub checks */
  wait_for_checks?: boolean
  /** a red CI check: rerun the failed jobs once per head and send a failing test the PR touches back to the Coder (default on) */
  auto_ci_recovery?: boolean
  /** merge only a PR whose head contains the current base, checked with local git; a branch that is behind is rebased first (default on) */
  require_up_to_date?: boolean
  /** the merge stage's ceiling when it waits for the GitHub checks, in minutes (5-240, default 60) */
  checks_max_wait_min?: number
  /** checks that must be present and green on the head before a merge (default: test) */
  required_checks?: string[]
}
export interface MergeOutcome {
  number: number
  pr: number
  outcome: MergeOutcomeKind
  detail: string
}
export interface MergeRunResult {
  workflow: string
  outcomes: MergeOutcome[]
}

export type SetupNeed =
  | 'no_active_workflow' | 'no_repo' | 'gh_missing' | 'gh_auth' | 'git_missing'
export interface RuntimeStatus {
  state: RuntimeState
  external_owner: string | null
  /** phase 4 */
  active_workflows: string[]
  repo: string | null
  running: number
  queued: number
  max_concurrent: number
  last_sync_at: string | null
  sync_error: string | null
  /** MIFAL_POLL_INTERVAL_S when set: the engine polls at this interval instead of the saved poll_interval_s */
  poll_interval_override_s: number | null
  needs_setup: SetupNeed[]
  /** phase 6: the repo has a profile (`.mifal/context/profile.json`); null/absent = unknown */
  has_profile?: boolean | null
  /** stacked umbrellas: umbrella number → queued sub-ticket runs that wait only for a free slot */
  waiting_for_slot?: Record<string, number>
}

export interface Board {
  repo: string | null
  /** phase 4: the workflow this board belongs to and its active version */
  workflow: string | null
  workflow_version: number | null
  columns: BoardColumn[]
  cards: BoardCard[]
  runtime: RuntimeStatus
  synced_at: string | null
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
}

export interface ProdVerifySettings {
  mode: ProdVerifyMode
  /** the workflow has a Prod verify node and the repo has `.mifal/prod/` */
  available: boolean
  paused: boolean
}

export interface IssueComment { author: string | null; body: string; created_at: string }
export interface IssueDetail {
  number: number
  title: string
  body: string
  url: string
  state: 'open' | 'closed'
  labels: string[]
  author: string | null
  assignees: string[]
  created_at: string
  updated_at: string
  comments: IssueComment[]
  runs: RunSummary[]
  blocked_by?: BlockerRef[]
  /** umbrellas (toggle on) */
  umbrella?: boolean
  parent?: number | null
  no_stack?: boolean
  stack_enabled?: boolean | null
  sub_tickets?: SubTicket[]
  /** a closed umbrella: the link to its summary comment */
  summary_url?: string | null
  merge_summary?: string | null
}

export interface MergeStageStep {
  name: string
  status: 'running' | 'succeeded' | 'failed' | 'skipped'
  detail: string
  started_at: string | null
  /** null while the step runs */
  finished_at: string | null
}

/** One merge stage of a task (`merge/stages/<n>.json`, docs/merge-stage.md). */
export interface MergeStageRecord {
  n: number
  status: 'running' | 'succeeded' | 'failed'
  /** timed out with the checks still running: shown as Waiting for CI, not Merge failed */
  waiting?: boolean
  pr: number
  head: string
  category: string | null
  detail: string
  /** the one-line summary of a failed stage */
  summary?: string | null
  cost_usd: number
  tokens: TokenUsage
  started_at: string | null
  finished_at: string | null
  /** the run whose PR the stage merges */
  run_seq: number | null
  steps: MergeStageStep[]
  /** `merge/resolve-<k>`: the Coder's conflict rounds, relative to the ticket directory */
  resolve_dirs: string[]
  /** what the CI run showed when the checks failed */
  ci?: MergeStageCi | null
}

export interface MergeStageCi {
  /** tests that failed even after the in-job retry */
  test_ids: string[]
  job: string
  run_url: string
  /** at most 2 KB */
  excerpt: string
  /** "reran the failed jobs (1 of 1)", "sent back to the Coder", "failed on tests this PR does not touch" */
  triage: string
}

export type FlakyState = 'active' | 'quarantined' | 'fixed'
export interface FlakyOccurrence {
  pr: number | null
  head: string
  run_url: string
  date: string
  source: string
  both_attempts_failed: boolean
}
/** One row of the flaky-test registry (docs/flaky-tests.md). */
export interface FlakyTest {
  test_id: string
  state: FlakyState
  count: number
  first_seen: string
  last_seen: string
  quarantined_at: string | null
  days_quarantined: number | null
  overdue: boolean
  fix_ticket: number | null
  quarantine_passes: number
  occurrences: FlakyOccurrence[]
}

export interface RunDetail {
  record: RunRecord
  /** phase 4: the run's workflow snapshot (null for explore runs) */
  workflow: WorkflowGraph | null
  columns: BoardColumn[]
  run_dir: string
  /** node id -> typical duration (ms) of a running test check; drives its progress bar */
  step_estimates?: Record<string, number>
  /** the merge stages of this run's PR, oldest first (failed and retried ones too) */
  merge_stages: MergeStageRecord[]
  /** stacked umbrellas: the run below and the runs stacked on top */
  stack?: RunStack | null
}

export interface DiffFileStat { path: string; additions: number; deletions: number }

export interface StepDetail {
  step: StepRecord
  output: string | null
  verdict: VerdictOutput | null
  result: CheckRunResult | null
  diff_files: DiffFileStat[] | null
  trace_lines: number
  /** phase 5 */
  planner?: PlannerOutput | null
  research?: ResearchItem[] | null
  /** User review steps; `output` is what the person is asked to read */
  review?: StepReview | null
}

export type SmokeStatus = 'pass' | 'fail' | 'error' | 'timeout' | 'skipped'
export interface SmokeResult {
  kind: 'api' | 'flow' | 'ticket'
  name: string
  status: SmokeStatus
  duration_ms: number
  error: string | null
  /** paths relative to the step folder */
  artifacts: { screenshot: string | null; trace: string | null; har: string | null }
}
export interface SmokeSummary { total: number; passed: number; failed: number; skipped?: number }
export interface SmokePass {
  name: 'base' | 'feature' | 'single'
  toggle: string | null
  toggle_state: string | null
  results: SmokeResult[]
  summary: SmokeSummary
}
/** smoke.json written by `mifal smoke` (docs/smoke.md) */
export interface SmokeReport {
  repo: string
  base_url: string
  ticket: string | null
  toggle: string | null
  passes: SmokePass[]
  warnings: string[]
  errors: string[]
  summary: SmokeSummary
}

export interface TracePage { entries: TraceEntry[]; next_offset: number; done: boolean }

/** phase 4: `workflow` is required for 'ready' (the claiming workflow) */
/** the card as the board showed it: the server refuses the move with 409 `stale` when it differs */
export interface ExpectedCard { column: string; run_seq: number | null }
export interface MoveIssueRequest { to: 'backlog' | 'ready'; workflow?: string | null; before?: number | null; expect?: ExpectedCard; confirm_replace?: boolean }
export interface ClaimIssueRequest { workflow: string }

/** "New ticket" on the board: `start` claims it for `workflow` (lands in Ready), otherwise it stays in the Backlog */
export type ToggleMode = 'auto' | 'yes' | 'no'
export interface CreateIssueRequest {
  title: string
  body: string
  start: boolean
  workflow?: string | null
  /** "Behind a toggle": auto = the planner decides, yes / no override it */
  toggle?: ToggleMode
}
export interface UpdateIssueRequest { title: string; body: string }
export type FollowUpStatus = 'pending' | 'closed' | 'ticket'
/** A reviewer's non-blocking "nice to fix" item; its run page is `/r/<repo>/runs/<run_ticket>/<run_seq>`. */
export interface FollowUp {
  id: number; summary: string; detail: string; reviewer: string
  run_ticket: string; run_seq: number; step_id: string
  status: FollowUpStatus; ticket_number: number | null; ticket_url: string | null; created_at: string
  /** The rank: set by the reviewer or by the one-time backfill; null while unranked. */
  impact: FollowUpImpact | null; effort: FollowUpEffort | null; category: string | null
  file: string | null; line: number | null; pr_number: number | null
  workflow_id: string | null; ranked_by: 'reviewer' | 'backfill' | null
  /** The issue number rows grouped into one ticket share. */
  group_ticket: number | null
  /** The source issue's title, the PR page and `file:line` at the PR's head; null when unknown. */
  ticket_title?: string | null; pr_url?: string | null; file_url?: string | null
}
export type FollowUpImpact = 'high' | 'medium' | 'low'
export type FollowUpEffort = 'S' | 'M' | 'L'
export interface FollowUpFilters { impact?: FollowUpImpact; reviewer?: string; category?: string; sort?: 'rank' | 'newest' }
/** `workflow` default: the item's own workflow, else the repo's default; `start` puts the issue in Ready. */
export interface CreateFollowUpTicketRequest { workflow?: string | null; start?: boolean }
export interface FollowUpsTicketRequest { ids: number[]; title: string; body: string; workflow?: string | null }
export interface FixedFollowUp { id: number; reason: string }
export interface LinkFollowUpsRequest { ids: number[]; issue_number: number; issue_url?: string | null }
export interface CreatedIssue { number: number; url: string; started: boolean; workflow: string | null }
export interface DraftChatMessage { role: 'user' | 'assistant'; content: string }
export interface DraftProposal { title: string; summary: string; acceptance: string[]; context: string }
/** One task of a suggested split; `blocked_by` holds 0-based indexes into the split list. */
export interface SplitTask extends DraftProposal { blocked_by: number[] }
export interface NewTask { key: string; title: string; body: string; blocked_by: string[] }
export interface CreateIssuesRequest {
  tasks: NewTask[]
  start: boolean
  workflow: string | null
  toggle: ToggleMode
  umbrella_title?: string | null
}
export interface BatchItem { key: string; number: number | null; url: string; started: boolean; error: string | null; warning: string | null }
export interface CreatedIssues { items: BatchItem[]; umbrella: CreatedIssue | null; umbrella_error: string | null }
export interface DraftChatRequest {
  title: string
  summary: string
  acceptance: string[]
  context: string
  messages: DraftChatMessage[]
  board?: BoardPayload
  skill?: ChatSkillRef
}
/** One whiteboard element as the bot reads it; freehand strokes and pictures are only counted (`count`) */
export interface BoardElement {
  id: string; type: string; text?: string; x: number; y: number; w: number; h: number; color?: string
  from?: string; to?: string; count?: number
}
export interface BoardPayload { elements: BoardElement[]; image_png_b64?: string | null }
/** A shape the bot adds to the board; arrows join other ops (or board elements) by id */
export interface BoardOp {
  kind: 'rect' | 'ellipse' | 'diamond' | 'text' | 'arrow'
  id?: string | null; x?: number | null; y?: number | null; w?: number | null; h?: number | null
  text?: string; color?: string | null; from?: string | null; to?: string | null
}
export interface DraftChatResponse { reply: string; proposal: DraftProposal | null; board_ops?: BoardOp[]; questions?: ChatQuestion[]; split?: SplitTask[] }
/** the workflow editor's chat: the client sends the graph it is editing; `proposal` is a complete edited graph to apply */
export interface WorkflowChatRequest { graph: WorkflowGraph; messages: DraftChatMessage[]; skill?: ChatSkillRef }
export interface WorkflowChatResponse { reply: string; proposal: WorkflowGraph | null; questions?: ChatQuestion[] }
/** The skill a chat turn runs: the client resends it on every turn while the skill stays loaded. */
export interface FollowUpsChatRequest { messages: DraftChatMessage[]; skill?: ChatSkillRef }
export interface FollowUpPick {
  title: string
  why: string
  impact: string
  effort: string
  files: string[]
  source_ids: number[]
  /** the drafted ticket: the text Preview shows and Create sends */
  draft: { title: string; body: string }
}
export interface FollowUpFixed { id: number; summary: string; reason: string }
export interface FollowUpsChatResponse { reply: string; picks: FollowUpPick[]; already_fixed: FollowUpFixed[]; questions?: ChatQuestion[] }
export interface ChatSkillRef { id: string; args?: string; /** false on the turn that starts the skill */ resume?: boolean }
export interface ChatQuestionOption { id: string; label: string }
/** A question a skill asks, shown as a selectable card. */
export interface ChatQuestion { id: string; question: string; options: ChatQuestionOption[] }
/** "Grill me": questions with selectable options, optional deep research (costly), then a summary and a proposal to approve */
export type GrillLevel = 'quick' | 'normal' | 'deep'
export type GrillContext =
  | { kind: 'ticket'; draft: DraftChatRequest; graph?: undefined }
  | { kind: 'workflow'; graph: WorkflowGraph; draft?: undefined }
export interface GrillOption { id: string; label: string }
export interface GrillQuestion { id: string; text: string; options: GrillOption[]; why: string }
export interface GrillQuestionsRequest { context: GrillContext; level: GrillLevel; text: string }
export interface GrillQuestionsResponse { questions: GrillQuestion[] }
export interface GrillResearchRequest { context: GrillContext; question: GrillQuestion; text: string }
export interface GrillResearchResponse { suggested_option_id: string | null; answer: string; context_notes: string; model: string }
export interface GrillAnswer { question: string; answer: string; source: 'option' | 'custom' | 'research'; notes?: string }
export interface GrillFinishRequest { context: GrillContext; level: GrillLevel; text: string; answers: GrillAnswer[] }
export interface GrillFinishResponse {
  summary: string
  suggestions: string[]
  proposal_draft: DraftProposal | null
  proposal_graph: WorkflowGraph | null
}
export interface RetryRequest { mode: 'scratch' | 'resume'; from_seq?: number | null; workflow?: string | null; expect?: ExpectedCard | null; confirm_replace?: boolean }

/** The run page's chat: the orchestrator answers and may propose actions, which the person confirms */
export interface RunChatMessage { role: 'user' | 'assistant'; content: string }
export type RunChatAction =
  | { type: 'retry'; mode: 'scratch' | 'resume'; from_seq: number | null }
  | { type: 'open_ticket'; title: string; body: string }
export interface RunChatRequest { messages: RunChatMessage[]; skill?: ChatSkillRef }
export interface RunChatResponse { reply: string; actions: RunChatAction[]; questions?: ChatQuestion[] }

export interface ValidationIssue {
  severity: 'error' | 'warning'
  code: string
  message: string
  node_id: string | null
  edge_id: string | null
}
/** 422 body of PUT …/workflows/{id}/active and of publish with `activate` */
export interface ActivationError { detail: string; issues: ValidationIssue[] }

export interface DoctorCheck {
  id: string // "git" | "repo" | "gh" | "gh_auth" | "sdk" | "claude_auth" | "workflow"
  label: string
  status: 'ok' | 'warn' | 'error'
  detail: string
  fix: string | null
}
export interface DoctorReport { checks: DoctorCheck[]; ok: boolean }

/** Production verify (docs/prod.md) */
export interface ProdResult { status: 'ok' | 'failed'; release: string; url: string; db_revision: string; summary: string; logs_hint: string | null }
export interface ProdRelease {
  at: string
  action: 'deploy' | 'rollback' | 'restore' | 'dry_run' | 'toggle'
  release: string
  sha: string | null
  db_revision: string
  result: 'ok' | 'failed'
  summary: string
  ticket: string | null
  run: number | null
}
export interface ProdStatus {
  prod: 'none' | 'configured'
  problems: string[]
  url: string | null
  setup_steps: string[]
  current: ProdResult | null
  history: ProdRelease[]
}
export interface ProdActionResult { result: ProdResult; entry: ProdRelease }

/** The Feature toggles card of the Production section (docs/toggles.md). Never carries a token value. */
export type TogglesSetupState = 'not_set_up' | 'ticket_open' | 'waiting_deploy' | 'cannot_connect' | 'connected'
export interface TogglesSetupTicket {
  number: number
  url: string
  state: 'open' | 'closed'
  run_status: RunStatus | null
  run_current: string[]
  pr: PrRef | null
}
export interface TogglesSetupView {
  state: TogglesSetupState
  stack: 'fastapi-sqlalchemy' | 'other'
  ticket: TogglesSetupTicket | null
  reason: string
  hint: string
  toggle_count: number | null
  admin_env: string
  smoke_env: string
  /** the variables to set in prod's environment */
  prod_env_names: string[]
  checked_at: string | null
}
/** The one copy action: the token value for one click. */
export interface TogglesSetupReveal { name: string; value: string }

/** The Smoke tests card (docs/smoke.md "Getting a suite"). */
export type SmokeCardState = 'none' | 'suite' | 'invalid'
export interface SmokeLastRun {
  /** "<ticket>/<seq>" for a verify run, the timestamp id of a manual run */
  id: string
  source: 'verify' | 'manual'
  at: string
  ok: boolean
  passed: number
  failed: number
  total: number
  ticket: string | null
  seq: number | null
  step: string | null
}
export interface SmokeCardView {
  state: SmokeCardState
  ref: string
  checks: number
  flows: number
  tickets: number
  error: string
  prod_url_set: boolean
  prod_configured: boolean
  setup_ticket: TogglesSetupTicket | null
  running: { id: string; started_at: string } | null
  last_run: SmokeLastRun | null
}
export interface SmokeRunView {
  id: string
  state: 'running' | 'done' | 'error' | 'interrupted'
  started_at: string
  finished_at: string | null
  error: string
  report: SmokeReport | null
}

/** The production setup wizard (docs/prod.md). Env fields are variable NAMES, never values. */
export interface ProdSetupItem { key: string; label: string; why: string; how_to: string; status: 'needed' | 'answered' | 'skipped' }
export interface ProdSetupSettings {
  url: string
  toggles_base: string
  admin_token_env: string | null
  smoke_token_env: string | null
  deploy_timeout_s: number
  logs: string | null
  env_names: string[]
  write_deploy_script: boolean
}
export interface ProdSetupChatRequest { messages: DraftChatMessage[]; settings: ProdSetupSettings }
export interface ProdSetupChatResponse { reply: string; items: ProdSetupItem[]; settings: ProdSetupSettings; ready: boolean }
export interface ProdSetupApplyRequest { settings: ProdSetupSettings; overwrite?: boolean }
export interface ProdSetupApplyResult { written: string[]; env_allow: string[] }

/** Phase 3: every repo event carries `repo`; `repos` is global (registry / repo state changed). */
export type ServerEvent =
  | { type: 'board'; repo: string; workflow: string | null }
  | { type: 'runtime'; repo: string; light?: boolean }
  | { type: 'run'; repo: string; ticket: string; seq: number }
  | { type: 'step'; repo: string; ticket: string; seq: number; step: string }
  | { type: 'trace'; repo: string; ticket: string; seq: number; step: string; offset: number; agent?: number | null }
  | { type: 'repos' }
  | { type: 'workflows'; repo: string }
  | { type: 'types' }
  /** phase 6 */
  | { type: 'knowledge'; repo: string }
  | { type: 'profile'; repo: string }
  /** phase 7 */
  | { type: 'brain'; repo: string }
  /** self-update state changed (global) */
  | { type: 'update' }
  | { type: 'features' }

// =============================================================================================
// Phase 3: multi-repo (docs/multirepo.md) — mirrors server/src/mifal/schemas.py
// =============================================================================================

export const REPO_ID_RE = /^[a-z0-9][a-z0-9-]{0,39}$/

export type TldrStyle = 'technical' | 'human'

export interface GlobalSettings {
  poll_interval_s: number
  /** cap on concurrently running runs across every repo */
  max_concurrent_total: number
  /** check scripts (test suites, builds) running at once across every repo on this machine */
  max_concurrent_checks: number
  default_model: string
  /** phase 5 */
  default_effort: Effort | null
  limits: RuntimeLimits
  /** phase 6: the post-run retro proposes learnings */
  learn_from_runs: boolean
  /** read by `mifal ui` at start (restart needed) */
  host: string
  port: number
  /** self-update of mifal's own checkout (docs/self-update.md) */
  self_update: SelfUpdateMode
  self_update_interval_s: number
  /** chat integrations (docs/chat.md); the bot token and allow-list live in the env, not here */
  chat: ChatSettings
  /** the board merge manager; off by default (it merges PRs on GitHub) */
  merge_manager: boolean
  /** the style of the TL;DR summary the built-in tldr skill adds to chat replies; technical by default */
  tldr_style?: TldrStyle
  /** kill switch: while on, no verify run deploys; runs wait before the deploy */
  pause_deploys?: boolean
  /** this machine's name when several mifal nodes share a repo; '' = one node, no claiming */
  node_name: string
  /** issue authors (GitHub login or email) whose Ready tasks a node takes by itself */
  auto_take_authors: string[]
}

export interface ChatSettings {
  telegram_enabled: boolean
}

export type ChatServiceState = 'disabled' | 'running' | 'missing_token' | 'error'

export interface ChatServiceStatus {
  name: string
  enabled: boolean
  state: ChatServiceState
  token_configured: boolean
  allowed_count: number
  error: string | null
  /** "@username", once `POST /api/chat/reload` has tested the connection */
  bot_username?: string | null
  /** ISO time of the last successful call */
  last_ok_at?: string | null
  /** seconds Telegram asked us to wait (rate limit) */
  retry_after_s?: number | null
}

/** `GET /api/chat/status`: never carries the token or the allowed ids */
export interface ChatStatus {
  services: ChatServiceStatus[]
  env_file: string
  token_env: string
  allowed_env: string
}

export type SelfUpdateMode = 'off' | 'notify' | 'auto'

export interface UpdateCommit {
  sha: string
  subject: string
}

/** `GET /api/update` */
export interface UpdateState {
  status: 'unavailable' | 'up_to_date' | 'available' | 'blocked' | 'waiting' | 'applying' | 'failed' | 'done'
  mode: SelfUpdateMode
  reason: string | null
  /** blocked: not_on_base | dirty | local_commits | manual_deps */
  blocker: string | null
  /** blocked (manual_deps): the command to run by hand */
  command: string | null
  behind: number
  commits: UpdateCommit[]
  current: string | null
  target: string | null
  needs_restart: boolean
  needs_reload: boolean
  running: number
  /** merge stages still running while the update waits */
  merging: number
  step: string | null
  error: string | null
  /** one per server process: a change means the restarted server is up */
  boot_id: string | null
}

/** null = inherit the global value */
export interface RuntimeLimitsOverride {
  agent_timeout_s: number | null
  agent_max_turns: number | null
  check_timeout_s: number | null
  run_max_cost_usd: number | null
  run_max_duration_s: number | null
}

/** `runtime:` in <repo>/.mifal/config.yaml; every null inherits */
export interface RepoSettings {
  repo: string | null
  base_branch: string | null
  /** null = 3 */
  max_concurrent: number | null
  default_model: string | null
  /** phase 5: null = inherit */
  default_effort: Effort | null
  limits: RuntimeLimitsOverride
  /** phase 4: null = first active `dev` workflow */
  default_workflow: string | null
  /** phase 6: env var names passed to agents and checks (values never leave the server) */
  env_allow: string[]
  /** phase 6: null = inherit */
  learn_from_runs: boolean | null
  /** umbrellas: null = inherit (on) */
  stack_umbrellas?: boolean | null
  /** null = inherit (off) */
  labels_locked?: boolean | null
  /** null = inherit (3 days) */
  worktree_keep_days?: number | null
}

export interface RepoSettingsView {
  overrides: RepoSettings
  /** global ⊕ overrides: what the engine uses */
  effective: RuntimeSettings
}

export type RepoState = 'ok' | 'missing' | 'not_git'

export interface RepoCounts {
  backlog: number
  ready: number
  running: number
  failed: number
  /** done with an open PR */
  in_review: number
  done: number
  /** phase 5: waiting in User review */
  review: number
}

export interface RepoSummary {
  id: string
  name: string
  path: string
  github: string | null
  position: number
  added_at: string
  state: RepoState
  state_detail: string | null
  /** null when not ok or the runtime is disabled */
  runtime: RuntimeStatus | null
  counts: RepoCounts
  /** queued/running runs, newest first, ≤5 */
  live: RunSummary[]
  /** phase 4: per active workflow */
  workflows: WorkflowCounts[]
  /** brain notes + raw entries waiting for review (nav badge) */
  knowledge_pending?: number
}

export interface RepoList {
  repos: RepoSummary[]
  last_repo: string | null
  running_total: number
  max_concurrent_total: number
}

export interface RepoConflict { kind: 'path' | 'github'; repo_id: string }

export interface PathInspection {
  input: string
  path: string
  exists: boolean
  is_dir: boolean
  is_git: boolean
  git_root: string | null
  github: string | null
  suggested_id: string | null
  suggested_name: string | null
  has_mifal: boolean
  /** phase-2 per-repo install found: it will be migrated */
  legacy_install: boolean
  conflict: RepoConflict | null
  /** why it can't be added as-is (null = addable) */
  error: string | null
}

export interface PathEntry { name: string; path: string; display: string; is_git: boolean }
export interface PathCompletion { prefix: string; entries: PathEntry[] }

export interface AddRepoRequest { path: string; id?: string | null; name?: string | null; explore: boolean }
export interface AddRepoResult { repo: RepoSummary; explore_run: RunSummary | null; notes: string[] }
export interface UpdateRepoRequest { id?: string; name?: string; path?: string; position?: number }

// =============================================================================================
// Phase 4: workflows (docs/workflows.md) — mirrors server/src/mifal/schemas.py
// =============================================================================================

export const WORKFLOW_ID_RE = /^[a-z0-9][a-z0-9-]{0,63}$/
export const TYPE_ID_RE = /^[a-z0-9][a-z0-9-]{0,39}$/
export const CLAIM_LABEL_PREFIX = 'mifal:wf:'

export const WORKFLOW_ICONS = [
  'code', 'gauge', 'bug', 'shield', 'rocket', 'book-open', 'flask-conical', 'chart-line', 'database', 'globe',
  'palette', 'wrench', 'zap', 'file-text', 'message-square', 'package', 'git-pull-request', 'bot',
  'sparkles', 'layers', 'activity', 'bell', 'lock', 'search',
] as const
export type WorkflowIcon = (typeof WORKFLOW_ICONS)[number]
export const WORKFLOW_COLORS = ['slate', 'blue', 'green', 'amber', 'red', 'violet', 'pink', 'teal'] as const
export type WorkflowColor = (typeof WORKFLOW_COLORS)[number]

export interface WorkflowGraph {
  schema_version: 1 | 2
  nodes: WorkflowNode[]
  edges: WorkflowEdge[]
}

export interface WorkflowMeta {
  id: string
  name: string
  /** required, one line */
  description: string
  type: string
  created_at: string
  /** null = inactive (no board, takes no issues) */
  active_version: number | null
  /** unclaimed issues must carry ALL of these to show on this workflow's backlog */
  filter_labels: string[]
}

export interface WorkflowVersionInfo { version: number; created_at: string; note: string | null; node_count: number }
export interface WorkflowVersion extends WorkflowVersionInfo { graph: WorkflowGraph }

export interface WorkflowCounts {
  workflow: string
  name: string
  type: string
  active_version: number | null
  backlog: number
  ready: number
  running: number
  failed: number
  in_review: number
  done: number
  /** phase 5: waiting in User review */
  review: number
}

export interface WorkflowSummary {
  meta: WorkflowMeta
  /** null = no version yet */
  latest_version: number | null
  has_draft: boolean
  draft_updated_at: string | null
  node_count: number
  counts: WorkflowCounts
  /** activation problems of the active version; [] when fine or inactive */
  issues: ValidationIssue[]
}

export interface WorkflowDetail extends WorkflowSummary {
  /** ascending */
  versions: WorkflowVersionInfo[]
  draft: WorkflowGraph | null
  /** graph of the latest version (the editor's base when there is no draft) */
  latest: WorkflowGraph | null
  import_skipped: string[]
}

interface CreateWorkflowBase { id: string; name: string; description: string; type: string }
export type CreateWorkflowRequest =
  /** phase 5: `template` = id within the type; null/absent = the type's first */
  | (CreateWorkflowBase & { source: 'template'; template?: string | null })
  | (CreateWorkflowBase & { source: 'empty' })
  | (CreateWorkflowBase & { source: 'copy'; copy_from: string })
  | (CreateWorkflowBase & { source: 'import'; from_repo: string; from_workflow: string; from_version?: number | null })
  | (CreateWorkflowBase & { source: 'content'; graph: WorkflowGraph })

export interface UpdateWorkflowRequest {
  name?: string
  description?: string
  type?: string
  filter_labels?: string[]
}
export interface PublishRequest { graph: WorkflowGraph; note?: string | null; activate: boolean }
export interface SetActiveVersionRequest { version: number | null }

export interface WorkflowType {
  id: string
  name: string
  icon: WorkflowIcon
  color: WorkflowColor
  builtin: boolean
  has_template: boolean
  /** phase 5 */
  template_count: number
}
/** phase 5: GET /api/workflow-templates item (graph check nodes have check_id null; thumbnails only) */
export interface WorkflowTemplateInfo {
  type: string
  id: string
  name: string
  description: string
  order: number
  node_count: number
  graph: WorkflowGraph
}
export interface CreateWorkflowTypeRequest { id?: string | null; name: string; icon: WorkflowIcon; color: WorkflowColor }
export interface UpdateWorkflowTypeRequest { name?: string; icon?: WorkflowIcon; color?: WorkflowColor }
export interface TypeUsage { repo: string; workflow: string }

// =============================================================================================
// Server logs (docs/logging.md)
export type LogLevel = 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL'

/** `GET /entries/{ref}`: an entry found by its ID and where it lives */
export interface EntryHit {
  ref: string
  kind: 'log' | 'ev' | 'tr'
  id: string
  entry: Record<string, unknown>
  where: { file?: string; ticket?: string; seq?: number; step?: string; agent?: number; line?: number }
}

export interface LogEntry {
  id?: string | null
  refs?: string[]
  ts: string
  level: LogLevel | string
  logger: string
  message: string
  repo: string | null
  exc?: string | null
}

export interface LogsView {
  entries: LogEntry[]
  truncated: boolean
}

export interface LogsParams {
  level?: LogLevel
  q?: string
  limit?: number
  /** only the line with this id, or lines that reference it */
  id?: string
}

// Phase 6: repo knowledge, verified checks, environment repair (docs/repo-knowledge.md)
// =============================================================================================

export type CheckKind = 'test' | 'lint' | 'typecheck' | 'build'
export const CHECK_KINDS: CheckKind[] = ['test', 'lint', 'typecheck', 'build']
export type StepNodeType = NodeType | 'repair'
/** synthetic target of setup (install) problems */
export const SETUP_TARGET = '__setup__'
export type FailureCategory = 'code' | 'environment'
export type StepFailureCategory = 'code' | 'environment' | 'preexisting'
export type CheckSource = 'profile' | 'generic' | 'pinned'
export type CommandStatus = 'pass' | 'fail' | 'error' | 'skipped' | 'unverified'
export type ProfileStatus = 'verified' | 'partial' | 'failed' | 'unverified'
export type KnowledgeDestination = 'claude_md' | 'memory'
export type MemoryType = 'project' | 'reference' | 'feedback'
export const CLAUDE_MD_SECTIONS = ['Commands', 'Testing', 'Setup', 'Layout', 'Conventions', 'Gotchas', 'Notes'] as const

export interface LearningDraft {
  title: string
  body_md: string
  destination: KnowledgeDestination
  section: string | null
  memory_type: MemoryType
  description: string
}
export interface EnvVarNote {
  name: string
  purpose: string
  required_for: ('install' | CheckKind | 'agents')[]
  secret: boolean
}
export interface VerifiedCommand {
  kind: 'install' | CheckKind
  command: string
  status: CommandStatus
  exit_code: number | null
  duration_ms: number | null
  output_tail: string
  /** .mifal/checks/<path>; null for install */
  check_path: string | null
  confidence: 'high' | 'medium' | 'low'
  note: string
}
export interface RepoProfile {
  schema_version: 1
  status: ProfileStatus
  /** null = bootstrapped from existing scripts, never verified */
  verified_at: string | null
  base_branch: string | null
  base_sha: string | null
  setup_files: string[]
  setup_fingerprint: string
  install: VerifiedCommand | null
  commands: Partial<Record<CheckKind, VerifiedCommand>>
  env: EnvVarNote[]
  explore_run: RunRef | null
}
export interface RepoProfileView {
  profile: RepoProfile | null
  /** setup files changed on the base branch since the profile was verified */
  stale: boolean
  checked_at: string | null
  /** an explore run is queued or running */
  verifying: boolean
  explore_run: RunRef | null
}
export interface ExploreRequest { mode: 'full' | 'verify' }
export interface SetupRecord {
  status: 'running' | 'pass' | 'fail' | 'skipped'
  command: string
  exit_code: number | null
  started_at: string | null
  duration_ms: number | null
  /** relative to the run folder ("setup.log"); served via GET …/runs/{t}/{s}/setup.log */
  log: string | null
  summary: string
}
export interface BaselineRef {
  base_sha: string
  status: 'pass' | 'fail' | 'unavailable'
  summary: string
  category: FailureCategory | null
}
export type RepairFix = 'check_command' | 'install_command' | 'env_vars' | 'code' | 'none'
export interface RepairOutput {
  diagnosis_md: string
  cause: 'environment' | 'check_script' | 'setup' | 'code' | 'unknown'
  fix: RepairFix
  command: string | null
  env_needed: string[]
  verified: boolean
  learnings: LearningDraft[]
}
export interface RepairRecord {
  target: string
  output: RepairOutput | null
  applied: boolean
  applied_summary: string
  check_path: string | null
}
export interface RetroRecord {
  status: 'running' | 'succeeded' | 'failed' | 'skipped'
  cost_usd: number
  items: string[]
  error: string | null
  finished_at: string | null
}
/** Phase 7: the brain (docs/brain.md) — mirrors schemas.py */
export type BrainChange = 'added' | 'modified' | 'deleted'
export interface BrainNote {
  id: string
  path: string
  title: string
  type: string
  repos: string[]
  sources: string[]
  verified: string | null
  updated: string | null
  team: boolean
  summary: string
  backlinks: number
  orphan: boolean
  stale: boolean
  obsidian_url: string | null
  /** how many agent steps were shown, inlined, opened and cited the note; last_used = last open, cite or inline */
  shown: number
  inlined: number
  opened: number
  cited: number
  last_used: string | null
}
export interface BrainPendingNote {
  id: string
  path: string
  change: BrainChange
  title: string
  type: string
  team: boolean
  diff: string
  body_md: string
  why: string
  solves: string
  /** failure | repair | answer | observation ("" for notes written before the evidence rule) */
  trigger?: string
  evidence?: string[]
  runs?: number
}
export interface BrainPending {
  branch: string | null
  base: string | null
  notes: BrainPendingNote[]
  created_at: string | null
  updating: boolean
  error: string | null
}
export interface BrainApproveRequest { accepted: string[]; reasons: Record<string, string> }
export interface BrainView {
  brain_dir: string
  pending: BrainPending
  notes: BrainNote[]
  raw_waiting: number
  lint: string[]
  /** the last 30 days of learnings; null while the toggle mifal-153-brain-evidence is off */
  learning_stats?: LearningStats | null
}
export interface LearningStats { proposed: number; dropped: number; candidates: number; expired: number; notes: number }
export interface KnowledgePrResult { pr: PrRef; items: string[] }
export interface EnvCandidate {
  name: string
  in_dotenv: boolean
  in_environ: boolean
  allowed: boolean
  suggested: boolean
  purpose: string
  secret: boolean
}

// ---- dashboard (GET /api/dashboard, docs/dashboard.md) ----

export interface DashStep {
  id: string
  role: string | null
  node_type: StepNodeType
  status: StepStatus
  started_at: string | null
  /** null while the step runs */
  finished_at: string | null
}
export interface DashPr { number: number; url: string; state: 'open' | 'closed' | 'merged' | null; merged_at: string | null }
export interface DashRun {
  seq: number
  kind: RunKind
  feedback_kind: 'review' | 'conflict' | 'verify' | 'checks' | 'sendback' | null
  status: RunStatus
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  waited_ms: number
  cost_usd: number
  tokens: TokenUsage
  billing: 'api' | 'subscription' | null
  error_reason: string | null
  pr: DashPr | null
  /** `verify` runs: the release that was deployed */
  release?: string | null
  steps: DashStep[]
}
export interface DashWorkflow { id: string | null; name: string; color: string }
export interface DashLane {
  key: string
  repo: string
  repo_name: string
  workflow: DashWorkflow
  explore: boolean
  issue_number: number | null
  title: string
  url: string | null
  running: boolean
  last_activity: string
  runs: DashRun[]
  /** merge stages, drawn after the runs */
  stages: MergeStageRecord[]
}
export interface DashLive { running: number; queued: number; waiting: number }
export interface DashKpiWindow {
  from: string
  to: string
  finished: number
  succeeded: number
  failed: number
  cancelled: number
  /** succeeded / (succeeded + failed) * 100; null with no succeeded or failed run */
  success_pct: number | null
  cost_usd: number
  tokens: TokenUsage
  billing_api: number
  billing_subscription: number
  prs_merged: number
  prs_closed: number
  merge_rate_pct: number | null
  median_lead_time_ms: number | null
}
export interface DashKpis { live: DashLive; current: DashKpiWindow; previous: DashKpiWindow }
export interface DashDay {
  /** local day in the request's `tz` (YYYY-MM-DD) */
  date: string
  succeeded: number
  failed: number
  cancelled: number
  other: number
  cost_usd: number
}
export interface DashBreakdownRow { key: string; label: string; count: number; cost_usd: number; duration_ms: number }
export interface DashFailureReason { reason: string; count: number }
export interface DashAttention {
  repo: string
  repo_name: string
  ticket: string
  seq: number
  issue_number: number | null
  title: string
  status: RunStatus
  reason: string | null
  at: string
}
export interface DashBreakdowns {
  by_role: DashBreakdownRow[]
  by_repo: DashBreakdownRow[]
  by_board: DashBreakdownRow[]
  failure_reasons: DashFailureReason[]
  attention: DashAttention[]
}
export interface DashboardResponse {
  from: string
  to: string
  tz: string
  lanes: DashLane[]
  total_lanes: number
  /** more lanes matched than were returned */
  truncated: boolean
  kpis: DashKpis
  series: DashDay[]
  breakdowns: DashBreakdowns
}
export interface DashboardParams {
  from?: string
  to?: string
  repo?: string[]
  workflow?: string[]
  status?: string
  kind?: string
  q?: string
  reason?: string
  tz?: string
  limit?: number
}

// ---- feature toggles (docs/toggles.md): /api/toggles
export type ToggleState = 'off' | 'testers' | 'on'

export interface ToggleView {
  name: string
  description: string
  state: ToggleState
  ticket: number | null
  pr: number | null
  created_at: string
  changed_at: string
  changed_by: string
}

export interface HistoryEntry {
  at: string
  by: string
  from_state: ToggleState | null
  to_state: ToggleState
  description: string
}

export interface Tester {
  ip: string
  label: string
}

export interface OrphanSpec {
  ticket: number
  toggle: string | null
  reason: 'no-toggle' | 'on-14d'
}

export interface ServiceToggles {
  repo: string
  name: string
  reachable: boolean
  error: string | null
  toggles: ToggleView[]
  testers: Tester[]
  machine_ip: string | null
  ticket_specs?: number[]
  orphan_specs?: OrphanSpec[]
}

export interface TogglesView {
  services: ServiceToggles[]
}

/** mifal's own toggles (docs/toggles.md, "mifal's own toggles"): /api/features. Only `off` and `on`. */
export interface FeatureToggle extends ToggleView {
  /** false: the code no longer declares it ("removed from code"); it can be deleted */
  declared: boolean
  /** on for 14 days or more */
  cleanup: boolean
}

export interface FeaturesView {
  toggles: FeatureToggle[]
  /** declared toggles created since the Toggles page was last opened */
  new: string[]
}

export interface TestersView {
  testers: Tester[]
  machine_ip: string | null
}

export interface CleanupTicket {
  number: number
  url: string
}

// ---- skills library (docs/skills.md)
export type SkillSourceKind = 'github' | 'local' | 'hub' | 'builtin'
export type SkillDoes = 'asks questions' | 'edits files' | 'runs scripts' | 'uses the network' | 'reads the repo'
export const SKILL_DOES: readonly SkillDoes[] = ['asks questions', 'edits files', 'runs scripts', 'uses the network', 'reads the repo']
export const SKILL_LABEL_MAX = 20
export interface Skill {
  id: string; name: string; source_kind: SkillSourceKind
  /** github: repo, path, ref; local: path; built-in: empty */
  source: Record<string, string>
  label: string; icon: string; purpose: string; when_to_use: string
  does: string[]; risks: string[]
  model: string | null; effort: Effort | null; budget_usd: number; allowed_tools: string[]; priority: number
  builtin: boolean; current_version: number; pin: string | null
  /** on in at least one place (a rule with state on) */
  active: boolean
  /** the enable review: when and for which version `allowed_tools` was approved (null = never) */
  approved_at: string | null; approved_version: number | null
  created_at: string; updated_at: string
}
export interface SkillFile { path: string; size: number }
export interface SkillVersion {
  version: number; pin: string; imported_at: string
  /** the version chats run (the enable review was saved for it) / the newest or rolled-back-to one */
  approved?: boolean; current?: boolean
}
export interface SkillDetail extends Skill { files: SkillFile[]; skill_md: string; versions: SkillVersion[] }
export interface SkillSource {
  kind: 'github' | 'local' | 'hub'
  url?: string | null; repo?: string | null; path?: string; ref?: string | null
}
export interface SkillHubResult { slug: string; name: string; description: string; version: string; author: string; source_name: string; installs: number }
export interface SkillHubSearch { results: SkillHubResult[]; has_more: boolean }
export interface SkillCandidate { path: string; name: string; description: string; already_imported: string | null; origin: string }
export interface SkillImportPreview { candidates: SkillCandidate[]; ref: string | null; sha: string | null; notes: string[] }
export interface SkillImportRequest { source: SkillSource; picks: string[] }
export interface SkillImportResult { imported: Skill[]; unchanged: Skill[]; failed: { path: string; error: string }[] }
export interface UpdateSkillRequest {
  label?: string; icon?: string; purpose?: string; when_to_use?: string; does?: SkillDoes[]; risks?: string[]
  priority?: number; model?: string | null; effort?: Effort | null; budget_usd?: number
}

// ---- skill updates, usage (docs/skills.md)
export interface SkillUpdateStatus {
  skill_id: string
  status: 'up_to_date' | 'available' | 'error' | 'unsupported'
  latest_pin: string | null; error: string | null
}
export interface SkillFileDiff {
  path: string; status: 'added' | 'removed' | 'changed'; binary: boolean
  old: string | null; new: string | null; truncated: boolean
}
export interface SkillUpdatePreview {
  skill_id: string; from_version: number; pin: string; files: SkillFileDiff[]
  purpose: string; when_to_use: string; does: string[]; risks: string[]
  /** risk flags the current version does not have */
  new_risks: string[]
}
export interface SkillUsageBucket { key: string; uses: number; cost_usd: number }
export interface SkillUsageItem {
  skill_id: string; label: string; uses: number; last_used: string | null; cost_usd: number
  avg_cost_usd: number | null; tokens: number; by_repo: SkillUsageBucket[]; by_chat_type: SkillUsageBucket[]
}
export interface SkillUsageReport { days: number; since: string; uses: number; cost_usd: number; skills: SkillUsageItem[] }
export const SKILL_USAGE_RANGES = [7, 30, 90] as const
export const MAX_SKILL_BUDGET_USD = 5

// ---- skill scopes (docs/skills.md)
export const SKILL_CHAT_TYPES = ['run', 'ticket', 'workflow', 'telegram', 'followups'] as const
export type SkillChatType = (typeof SKILL_CHAT_TYPES)[number]
/** the fixed list of extra tools a skill can ask for; ReadRepo = read-only repo */
export const SKILL_EXTRA_TOOLS = ['WebSearch', 'WebFetch', 'ReadRepo'] as const
export type SkillExtraTool = (typeof SKILL_EXTRA_TOOLS)[number]
export type SkillScope = 'global' | 'repo' | 'chat'
export type SkillRuleState = 'on' | 'off'
export interface SkillRule { scope: SkillScope; repo: string | null; chat_type: SkillChatType | null; state: SkillRuleState }
export interface SkillRuleEntry extends SkillRule { skill_id: string }
export interface PutSkillRulesRequest { rules: SkillRule[] }
export interface ApproveSkillRequest { allowed_tools: SkillExtraTool[]; version: number }
export interface ActiveSkill { skill: Skill; rule: SkillRule }
