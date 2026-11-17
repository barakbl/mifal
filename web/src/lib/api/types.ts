// SHARED CONTRACT — mirrors server/src/mifal/schemas.py. See docs/phase1.md §4–5.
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
