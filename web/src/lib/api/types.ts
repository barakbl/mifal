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
  /** phase 3: agent/check files an import kept (the target already had them with different content) */
  import_skipped?: string[]
}

export type CreateFactoryRequest =
  | { name: string; source: 'empty' }
  | { name: string; source: 'template' }
  | { name: string; source: 'copy'; copy_from: string }
  | { name: string; source: 'content'; factory: Factory }
  /** phase 3: copy a factory (+ the agent/check files it uses) from another registered repo */
  | { name: string; source: 'import'; from_repo: string; from_factory: string }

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
  /** PHASE 3 (removed by the build) */
  factory_name: string | null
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
  /** PHASE 3 (removed by the build) */
  factory_name: string | null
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
  /** phase 4: claiming workflow (null = unclaimed) */
  workflow_id: string | null
  /** bare trigger label, no workflow could be chosen */
  needs_workflow: boolean
}

export type SetupNeed =
  | 'no_active_workflow' | 'no_repo' | 'gh_missing' | 'gh_auth' | 'git_missing'
  /** PHASE 3 (removed by the build) */
  | 'no_active_factory'
export interface RuntimeStatus {
  state: RuntimeState
  external_owner: string | null
  /** PHASE 3 (removed by the build) */
  active_factory: string | null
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
}

export interface Board {
  repo: string | null
  /** phase 4: the workflow this board belongs to and its active version */
  workflow: string | null
  workflow_version: number | null
  /** PHASE 3 (removed by the build) */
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

/** phase 4: `workflow` is required for 'ready' (the claiming workflow) */
export interface MoveIssueRequest { to: 'backlog' | 'ready'; workflow?: string | null; before?: number | null }
export interface ClaimIssueRequest { workflow: string }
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

/** Phase 3: every repo event carries `repo`; `repos` is global (registry / repo state changed). */
export type ServerEvent =
  | { type: 'board'; repo: string; workflow: string | null }
  | { type: 'runtime'; repo: string }
  | { type: 'run'; repo: string; ticket: string; seq: number }
  | { type: 'step'; repo: string; ticket: string; seq: number; step: string }
  | { type: 'trace'; repo: string; ticket: string; seq: number; step: string; offset: number }
  | { type: 'repos' }
  | { type: 'workflows'; repo: string }
  | { type: 'types' }

// =============================================================================================
// Phase 3: multi-repo (docs/multirepo.md) — mirrors server/src/mifal/schemas.py
// =============================================================================================

export const REPO_ID_RE = /^[a-z0-9][a-z0-9-]{0,39}$/

export interface GlobalSettings {
  poll_interval_s: number
  /** cap on concurrently running runs across every repo */
  max_concurrent_total: number
  default_model: string
  limits: RuntimeLimits
  /** read by `mifal ui` at start (restart needed) */
  host: string
  port: number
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
  limits: RuntimeLimitsOverride
  /** phase 4: null = first active `dev` workflow */
  default_workflow: string | null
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
// Phase 4: workflows (docs/workflows.md) — mirrors server/src/mifal/schemas.py. `Factory`/`FactoryNode`/
// `FactoryEdge` above are renamed by the build to `WorkflowGraph` (nodes/edges only) / `WorkflowNode` / `WorkflowEdge`.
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
  nodes: FactoryNode[]
  edges: FactoryEdge[]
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
  | (CreateWorkflowBase & { source: 'template' })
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
}
export interface CreateWorkflowTypeRequest { id?: string | null; name: string; icon: WorkflowIcon; color: WorkflowColor }
export interface UpdateWorkflowTypeRequest { name?: string; icon?: WorkflowIcon; color?: WorkflowColor }
export interface TypeUsage { repo: string; workflow: string }
