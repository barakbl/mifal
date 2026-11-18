// SHARED CONTRACT — mirrors server/src/mifal/schemas.py. See docs/phase1.md §4–5 and docs/phase2.md.
// Do not change without updating the server and the spec.

export type NodeType = 'start' | 'agent' | 'check' | 'join' | 'end'
export type Outcome = 'done' | 'pass' | 'fail'

/**
 * Outcomes each node type can emit. `end` emits nothing.
 * Several edges may share one outcome: they run in parallel (fan-out). A `join` waits for all its incoming branches.
 */
export const NODE_OUTCOMES: Record<NodeType, Outcome[]> = {
  start: ['done'],
  agent: ['done'],
  check: ['pass', 'fail'],
  join: ['pass', 'fail'],
  end: [],
}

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
}
export interface CheckNode extends BaseNode {
  type: 'check'
  /** SQLite id from GET /api/checks; null = not chosen yet (draft) */
  check_id: number | null
}
/** Waits for every incoming branch. pass = all approved, fail = any requested changes. */
export interface JoinNode extends BaseNode {
  type: 'join'
}
export interface EndNode extends BaseNode {
  type: 'end'
  final_label: string | null
}
export type FactoryNode = StartNode | AgentNode | CheckNode | JoinNode | EndNode

export interface FactoryEdge {
  id: string
  source: string
  target: string
  outcome: Outcome
  /** GitHub label applied when the edge is traversed */
  label: string | null
  /** only meaningful on loops (e.g. fail → back to coder) */
  max_retries: number | null
}

export interface Factory {
  schema_version: 1
  name: string
  description: string
  nodes: FactoryNode[]
  edges: FactoryEdge[]
}

export interface FactorySummary {
  name: string
  description: string
  node_count: number
  updated_at: string // ISO 8601
  has_draft: boolean
}

export interface FactoryDetail {
  name: string
  factory: Factory
  updated_at: string
  draft: Factory | null
  draft_updated_at: string | null
}

export type CreateFactoryRequest =
  | { name: string; source: 'empty' }
  | { name: string; source: 'template' }
  | { name: string; source: 'copy'; copy_from: string }
  | { name: string; source: 'content'; factory: Factory }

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
}

export interface ApiError {
  detail: string
}

export const FACTORY_NAME_RE = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/

// =====================================================================================
// Phase 2: runtime. Mirrors the "phase 2" section of server/src/mifal/schemas.py.
// Timestamps are ISO 8601 UTC strings.
// =====================================================================================

export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted'
export type StepStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted' | 'skipped'
export type RunKind = 'issue' | 'feedback' | 'explore'
export type Verdict = 'approve' | 'request_changes'
export type FindingSeverity = 'blocking' | 'should_fix' | 'nice_to_have'
export type AgentRole = 'planner' | 'coder' | 'reviewer' | 'explorer'
export type RuntimeState = 'running' | 'paused' | 'external' | 'stopped'

export const TICKET_RE = /^(explore|[0-9]{1,9})$/

export interface TokenUsage {
  input: number
  output: number
  cache_read: number
  cache_write: number
}

/** reason: retries_exhausted | step_error | cancelled | no_changes | git_error | github_error | interrupted |
 * invalid_factory | no_active_factory | limit:agent_timeout | limit:agent_turns | limit:check_timeout |
 * limit:run_cost | limit:run_duration (open set) */
export interface RunError {
  reason: string
  message: string
  step: string | null
}

export interface IssueRef { number: number; title: string; url: string }
export interface PrRef { number: number; url: string }
export interface RunRef { ticket: string; seq: number; from_step: string | null }
export interface FeedbackRef { pr_number: number; review_id: number; reviewer: string; submitted_at: string }

export interface Finding {
  severity: FindingSeverity
  summary: string
  file: string | null
  line: number | null
  fix: string | null
  reviewer: string | null
}
export interface VerdictOutput {
  verdict: Verdict
  summary: string
  findings: Finding[]
}

export interface ExploreResult { factory_name: string; files: string[] }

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
  limits: RuntimeLimits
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
}

export interface StepRecord {
  schema_version: 1
  id: string // "04-coder"
  index: number
  node_id: string
  node_type: NodeType
  node_name: string
  agent: string | null
  check_id: number | null
  check_path: string | null
  role: AgentRole | null
  model: string | null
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
}

export interface Activation { node_id: string; via_edge: string | null; parents: string[]; group: string | null }
export interface JoinState { arrived: string[] }

export interface RunRecord {
  schema_version: 1
  ticket: string
  seq: number
  kind: RunKind
  status: RunStatus
  factory_name: string | null
  issue: IssueRef | null
  branch: string | null
  base_branch: string | null
  base_sha: string | null
  worktree: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  cost_usd: number
  tokens: TokenUsage
  steps: StepRecord[]
  active: string[]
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
}

export type RunEventType =
  | 'run.created' | 'run.started' | 'run.resumed' | 'run.finished' | 'step.started' | 'step.finished'
  | 'label.added' | 'label.removed' | 'comment.created' | 'comment.updated' | 'pr.opened' | 'pr.replied'
  | 'git.commit' | 'git.push' | 'limit.hit' | 'error' | 'info'
export interface RunEvent {
  ts: string
  type: RunEventType
  message: string
  data: Record<string, unknown>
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
  factory_name: string | null
  issue: IssueRef | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  cost_usd: number
  error: RunError | null
  pr: PrRef | null
  current: string[]
}

export type BoardColumnKind = 'backlog' | 'ready' | 'node' | 'group' | 'done' | 'failed'
export interface BoardColumn {
  id: string // "backlog" | "ready" | "node:<id>" | "group:<join id>" | "done" | "failed"
  kind: BoardColumnKind
  title: string
  node_ids: string[]
  node_type: NodeType | null
  count: number
}

export interface BranchStatus { node_id: string; name: string; status: StepStatus; verdict: Verdict | null }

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
  run: CardRun | null
  feedback_pending: boolean
}

export type SetupNeed = 'no_active_factory' | 'no_repo' | 'gh_missing' | 'gh_auth' | 'git_missing'
export interface RuntimeStatus {
  state: RuntimeState
  external_owner: string | null
  active_factory: string | null
  repo: string | null
  running: number
  queued: number
  max_concurrent: number
  last_sync_at: string | null
  sync_error: string | null
  /** MIFAL_POLL_INTERVAL_S when set: the engine polls at this interval instead of the saved poll_interval_s */
  poll_interval_override_s: number | null
  needs_setup: SetupNeed[]
}

export interface Board {
  repo: string | null
  active_factory: string | null
  columns: BoardColumn[]
  cards: BoardCard[]
  runtime: RuntimeStatus
  synced_at: string | null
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
}

export interface RunDetail {
  record: RunRecord
  factory: Factory | null
  columns: BoardColumn[]
  run_dir: string
}

export interface DiffFileStat { path: string; additions: number; deletions: number }

export interface StepDetail {
  step: StepRecord
  output: string | null
  verdict: VerdictOutput | null
  result: CheckRunResult | null
  diff_files: DiffFileStat[] | null
  trace_lines: number
}

export interface TracePage { entries: TraceEntry[]; next_offset: number; done: boolean }

export interface MoveIssueRequest { to: 'backlog' | 'ready'; before?: number | null }
export interface RetryRequest { mode: 'scratch' | 'resume' }
export interface ActiveFactoryRequest { name: string }

export interface ValidationIssue {
  severity: 'error' | 'warning'
  code: string
  message: string
  node_id: string | null
  edge_id: string | null
}
/** 422 body of PUT /api/runtime/active-factory */
export interface ActivationError { detail: string; issues: ValidationIssue[] }

export interface DoctorCheck {
  id: string // "git" | "repo" | "gh" | "gh_auth" | "sdk" | "claude_auth" | "factory"
  label: string
  status: 'ok' | 'warn' | 'error'
  detail: string
  fix: string | null
}
export interface DoctorReport { checks: DoctorCheck[]; ok: boolean }

export type ServerEvent =
  | { type: 'board' }
  | { type: 'runtime' }
  | { type: 'run'; ticket: string; seq: number }
  | { type: 'step'; ticket: string; seq: number; step: string }
  | { type: 'trace'; ticket: string; seq: number; step: string; offset: number }
