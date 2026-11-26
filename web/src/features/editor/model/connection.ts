import { NODE_OUTCOMES, ROLE_OUTCOMES } from '@/lib/api/types'
import type { AgentRole, AgentSummary, WorkflowGraph, Outcome } from '@/lib/api/types'
import type { WorkflowNode } from './graph-types'

export const OUTCOME_LABEL: Record<Outcome, string> = {
  done: 'done', pass: 'pass', fail: 'fail', research: 'research', ask: 'ask', no_changes: 'no changes', answered: 'answered', deep: 'deep',
}

/** What the editor needs to know about an agent file to decide which outcomes its node can emit. */
export type AgentRoles = Pick<AgentSummary, 'file' | 'role'>[]

const ROLES = new Set<string>(Object.keys(ROLE_OUTCOMES))

/** The agent file's explicit role (frontmatter), or null when unset/unknown. */
export function explicitRole(node: Pick<Extract<WorkflowNode, { type: 'agent' }>, 'agent'>, agents?: AgentRoles | null): AgentRole | null {
  const r = agents?.find((a) => a.file === node.agent)?.role
  return r && ROLES.has(r) ? (r as AgentRole) : null
}

/**
 * The role the server resolves for an agent node: the agent file's role, else reviewer when its `done` edge goes to
 * a join, else coder. `planner` is only ever explicit.
 */
export function resolveRole(graph: WorkflowGraph, node: Extract<WorkflowNode, { type: 'agent' }>, agents?: AgentRoles | null): AgentRole {
  const explicit = explicitRole(node, agents)
  if (explicit) return explicit
  const toJoin = graph.edges.some(
    (e) => e.source === node.id && e.outcome === 'done' && graph.nodes.find((n) => n.id === e.target)?.type === 'join',
  )
  return toJoin ? 'reviewer' : 'coder'
}

/** Outcomes a node shows handles for: role based for agents (plus any already-wired outcome, so no edge is orphaned). */
export function outcomesFor(node: WorkflowNode | undefined, graph?: WorkflowGraph, agents?: AgentRoles | null): Outcome[] {
  if (!node) return []
  if (node.type !== 'agent' || !graph) return NODE_OUTCOMES[node.type]
  const base = ROLE_OUTCOMES[resolveRole(graph, node, agents)]
  const used = graph.edges.filter((e) => e.source === node.id).map((e) => e.outcome)
  return NODE_OUTCOMES.agent.filter((o) => base.includes(o) || used.includes(o))
}

export type ConnectionCheck = { ok: true } | { ok: false; reason: string }

/**
 * Outcomes `sourceId` can still emit. Several edges may share an outcome (parallel fan-out), so every outcome of
 * the source stays available. `ignoreEdgeId` is kept for call sites that re-assign an existing edge.
 */
export function freeOutcomes(graph: WorkflowGraph, sourceId: string, _ignoreEdgeId?: string, agents?: AgentRoles | null): Outcome[] {
  return outcomesFor(graph.nodes.find((n) => n.id === sourceId), graph, agents)
}

/**
 * Whether a new edge source --outcome--> target is permitted. Cycles and self-loops are allowed.
 * `agents` (when known) enables the role rules: research/ask only from planners, no_changes only from coders.
 */
export function canConnect(
  graph: WorkflowGraph,
  sourceId: string,
  outcome: Outcome | null | undefined,
  targetId: string,
  ignoreEdgeId?: string,
  agents?: AgentRoles | null,
): ConnectionCheck {
  const src = graph.nodes.find((n) => n.id === sourceId)
  const tgt = graph.nodes.find((n) => n.id === targetId)
  if (!src || !tgt) return { ok: false, reason: 'Unknown node' }
  if (src.type === 'end') return { ok: false, reason: 'End nodes have no outputs' }
  if (!outcome || !NODE_OUTCOMES[src.type].includes(outcome)) {
    return { ok: false, reason: `${src.type} nodes cannot emit "${outcome ?? ''}"` }
  }
  if (src.type === 'agent' && agents) {
    const role = resolveRole(graph, src, agents)
    if ((outcome === 'research' || outcome === 'ask' || outcome === 'deep') && explicitRole(src, agents) !== 'planner') {
      return { ok: false, reason: `Only a Planner agent can use "${outcome}" (this one is ${explicitRole(src, agents) ?? 'not a planner'})` }
    }
    if (outcome === 'no_changes' && role !== 'coder') {
      return { ok: false, reason: `Only a Coder agent can report "no changes" (this one is a ${role})` }
    }
  }
  if (outcome === 'research' && tgt.type !== 'research') {
    return { ok: false, reason: '"research" can only go to a Research node' }
  }
  if (outcome === 'ask' && tgt.type !== 'review') {
    return { ok: false, reason: '"ask" can only go to a User review node' }
  }
  const dup = graph.edges.some(
    (e) => e.source === sourceId && e.outcome === outcome && e.target === targetId && e.id !== ignoreEdgeId,
  )
  if (dup) return { ok: false, reason: `"${outcome}" is already connected to "${tgt.name}"` }
  return { ok: true }
}

/** Outcomes of source that could legally connect to target. */
export function connectableOutcomes(graph: WorkflowGraph, sourceId: string, targetId: string, agents?: AgentRoles | null): Outcome[] {
  return freeOutcomes(graph, sourceId, undefined, agents).filter((o) => canConnect(graph, sourceId, o, targetId, undefined, agents).ok)
}

/** Valid targets for source/outcome. */
export function connectableTargets(graph: WorkflowGraph, sourceId: string, outcome: Outcome, agents?: AgentRoles | null): WorkflowNode[] {
  // Start is the entry point: offering it as a target in pickers would only create odd loops.
  return graph.nodes.filter((n) => n.type !== 'start' && canConnect(graph, sourceId, outcome, n.id, undefined, agents).ok)
}
