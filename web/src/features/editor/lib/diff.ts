import type { WorkflowEdge, WorkflowNode } from '../model/graph-types'
import type { WorkflowGraph } from '@/lib/api/types'

/** How a node/edge differs between two versions of a workflow. */
export type DiffMark = 'added' | 'removed' | 'changed' | 'moved'

export interface NodeChange {
  id: string
  before: WorkflowNode
  after: WorkflowNode
  /** property names that differ (never `position`) */
  fields: string[]
}
export interface NodeMove { id: string; before: WorkflowNode; after: WorkflowNode }
export interface EdgeChange {
  id: string
  before: WorkflowEdge
  after: WorkflowEdge
  fields: string[]
}

export interface GraphDiff {
  nodes: { added: WorkflowNode[]; removed: WorkflowNode[]; changed: NodeChange[]; moved: NodeMove[] }
  edges: { added: WorkflowEdge[]; removed: WorkflowEdge[]; changed: EdgeChange[] }
  /** true when the two graphs are identical (positions included) */
  empty: boolean
  /** true when nothing but positions differ */
  onlyMoved: boolean
}

const eq = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null)

function changedFields(a: object, b: object, skip: string[] = []): string[] {
  const x = a as Record<string, unknown>
  const y = b as Record<string, unknown>
  const keys = new Set([...Object.keys(x), ...Object.keys(y)])
  return [...keys].filter((k) => !skip.includes(k) && !eq(x[k], y[k])).sort()
}

/**
 * Client-side diff of two graphs, matched by node/edge id. `diffGraphs(base, next)` reads "what changed going from
 * `base` to `next`": `added` exists only in `next`, `removed` only in `base`. A node whose only difference is its
 * position is reported under `moved`, not `changed`.
 */
export function diffGraphs(base: WorkflowGraph, next: WorkflowGraph): GraphDiff {
  const baseNodes = new Map(base.nodes.map((n) => [n.id, n]))
  const nextNodes = new Map(next.nodes.map((n) => [n.id, n]))
  const nodes: GraphDiff['nodes'] = {
    added: next.nodes.filter((n) => !baseNodes.has(n.id)),
    removed: base.nodes.filter((n) => !nextNodes.has(n.id)),
    changed: [],
    moved: [],
  }
  for (const after of next.nodes) {
    const before = baseNodes.get(after.id)
    if (!before) continue
    const fields = changedFields(before, after, ['position'])
    if (fields.length) nodes.changed.push({ id: after.id, before, after, fields })
    else if (!eq(before.position, after.position)) nodes.moved.push({ id: after.id, before, after })
  }

  const baseEdges = new Map(base.edges.map((e) => [e.id, e]))
  const nextEdges = new Map(next.edges.map((e) => [e.id, e]))
  const edges: GraphDiff['edges'] = {
    added: next.edges.filter((e) => !baseEdges.has(e.id)),
    removed: base.edges.filter((e) => !nextEdges.has(e.id)),
    changed: [],
  }
  for (const after of next.edges) {
    const before = baseEdges.get(after.id)
    if (!before) continue
    const fields = changedFields(before, after)
    if (fields.length) edges.changed.push({ id: after.id, before, after, fields })
  }

  const structural =
    nodes.added.length + nodes.removed.length + nodes.changed.length + edges.added.length + edges.removed.length + edges.changed.length
  return { nodes, edges, empty: structural + nodes.moved.length === 0, onlyMoved: structural === 0 && nodes.moved.length > 0 }
}

/** id → mark for the canvas overlay (nodes and edges share one id space only by prefix convention, so keep apart). */
export function diffMarks(d: GraphDiff): { nodes: Map<string, DiffMark>; edges: Map<string, DiffMark> } {
  const nodes = new Map<string, DiffMark>()
  const edges = new Map<string, DiffMark>()
  for (const n of d.nodes.added) nodes.set(n.id, 'added')
  for (const n of d.nodes.removed) nodes.set(n.id, 'removed')
  for (const c of d.nodes.changed) nodes.set(c.id, 'changed')
  for (const m of d.nodes.moved) nodes.set(m.id, 'moved')
  for (const e of d.edges.added) edges.set(e.id, 'added')
  for (const e of d.edges.removed) edges.set(e.id, 'removed')
  for (const c of d.edges.changed) edges.set(c.id, 'changed')
  return { nodes, edges }
}

/** `base` graph plus the nodes/edges that only exist there (rendered as ghosts when comparing). */
export function withGhosts(next: WorkflowGraph, d: GraphDiff): WorkflowGraph {
  if (!d.nodes.removed.length && !d.edges.removed.length) return next
  return { ...next, nodes: [...next.nodes, ...d.nodes.removed], edges: [...next.edges, ...d.edges.removed] }
}

const FIELD_LABEL: Record<string, string> = {
  name: 'name', agent: 'agent', model: 'model', check_id: 'check', check_kind: 'check kind', trigger_label: 'trigger label',
  final_label: 'final label', feedback_target: 'feedback target', type: 'type', label: 'label',
  max_retries: 'max retries', effort: 'effort', max_agents: 'max agents', max_rounds: 'max rounds',
  allow_curl: 'allow curl', run_on: 'run on', in_autonomous: 'in autonomous umbrellas', lean_review_rounds: 'keep approvals', check_blocking_findings: 'check blocking findings', instructions: 'instructions', outcome: 'outcome', source: 'from', target: 'to',
}
export const fieldLabel = (f: string) => FIELD_LABEL[f] ?? f.replace(/_/g, ' ')
