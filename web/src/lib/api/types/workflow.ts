import type { ValidationIssue } from './agents'
import type { CheckKind } from './knowledge'
import type { AgentRole } from './runs'
import { OPUS } from '@/lib/models'

export type NodeType = 'start' | 'agent' | 'check' | 'join' | 'end' | 'research' | 'review' | 'studio' | 'net' | 'prod_verify'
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
  /** Feature design (docs/design-studio.md): the run parks at the studio like a User review */
  studio: ['answered'],
  /** Safety net (docs/safety-net.md): the umbrella parks at the net like a User review */
  net: ['answered'],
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
  checker: ['done'],
  librarian: ['done'],
  orchestrator: ['done'],
  manager: ['done'],
  challenger: ['done'],
}

/** phase 5: reasoning effort (Agent SDK EffortLevel); null = not passed (model default) */
export type Effort = 'low' | 'medium' | 'high' | 'xhigh' | 'max'
/** #1308: "Use the Planner's effort tip": off | on | compare */
export type TipEffort = 'off' | 'on' | 'compare'
/** #1350: "Use the Planner's model tip": off | on | compare */
export type TipModel = 'off' | 'on' | 'compare'
/** #1382: "Stronger Planner": off | on | compare */
export type PlannerBoost = 'off' | 'on' | 'compare'
export const EFFORTS: Effort[] = ['low', 'medium', 'high', 'xhigh', 'max']
export const RESEARCH_DEFAULT_MODEL = OPUS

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
  /** issue #739: reviewers only. "every" = every change; "panel" = the review panel rule decides. null/absent = the reviewer's default (panel for Code and Security) */
  run_on?: 'every' | 'panel' | null
  /** issue #1526: reviewers only. In an autonomous umbrella "ticket" = runs in each work ticket, "gate" = skipped there ("At the gate"). null/absent = the default of the step */
  in_autonomous?: 'ticket' | 'gate' | null
}
export interface CheckNode extends BaseNode {
  type: 'check'
  /** SQLite id from GET /api/checks; null = not chosen yet (draft) */
  check_id: number | null
  /** phase 6: run the repo's check of this kind (profile → generic seed); wins over check_id when set */
  check_kind?: CheckKind | null
  /** GitHub CI only (#393): minutes to wait for the checks; null/absent = the board's `checks_max_wait_min` */
  wait_max_min?: number | null
  /** GitHub CI only: re-run the failed jobs once when only known flaky tests (or no test) failed (absent = on) */
  rerun_flaky?: boolean
  /** issue #1526: as on the agent node; null/absent = the default of the check kind (`ci` and `contract` wait for the gate) */
  in_autonomous?: 'ticket' | 'gate' | null
}
/** Waits for every incoming branch. pass = all approved, fail = any requested changes. */
export interface JoinNode extends BaseNode {
  type: 'join'
  /** issue #213: keep approvals across fix rounds and take one fix round when nothing is blocking (absent = on) */
  lean_review_rounds?: boolean
  /** issue #252: one read-only step checks each blocking finding before a fix round (absent = on) */
  check_blocking_findings?: boolean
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
/** Feature design: the studio the run parks at; Finish / Close design continue it along `answered`. */
export interface StudioNode extends BaseNode {
  type: 'studio'
  instructions: string | null
  /** model / effort of the first build and of Apply changes; null = the default */
  build_model?: string | null
  build_effort?: Effort | null
  apply_model?: string | null
  apply_effort?: Effort | null
}
/** Safety net: the stage the umbrella parks at while the net is built; closing the net continues it along `answered`. */
export interface NetNode extends BaseNode {
  type: 'net'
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
export type WorkflowNode = StartNode | AgentNode | CheckNode | JoinNode | EndNode | ResearchNode | ReviewNode | StudioNode | NetNode | ProdVerifyNode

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
  /** `labeled` (default): the Backlog lists only tickets claimed for this board; `all` also lists open unclaimed ones */
  backlog?: 'labeled' | 'all'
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
  needs_review?: number
  merging?: number
  merge_failed?: number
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
  backlog?: 'labeled' | 'all'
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
