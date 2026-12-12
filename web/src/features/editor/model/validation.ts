import { NODE_OUTCOMES } from '@/lib/api/types'
import type { CheckSummary, WorkflowGraph } from '@/lib/api/types'
import { explicitRole, resolveRole, type AgentRoles } from './connection'
import type { WorkflowNode } from './graph-types'

export type Severity = 'error' | 'warning'

export interface Issue {
  severity: Severity
  nodeId?: string
  edgeId?: string
  message: string
  /** stable rule code, handy for tests and grouping */
  code: string
}

export interface ValidationContext {
  /** Registered checks; when omitted, check existence is not verified. */
  checks?: Pick<CheckSummary, 'id' | 'missing'>[]
  /** Agent files with roles; when omitted the role rules (research/ask/no_changes) are skipped. */
  agents?: AgentRoles
}

/** Nodes reachable from the given start ids following any edge. */
export function reachableFrom(graph: WorkflowGraph, startIds: string[]): Set<string> {
  const adj = new Map<string, string[]>()
  for (const e of graph.edges) {
    const list = adj.get(e.source)
    if (list) list.push(e.target)
    else adj.set(e.source, [e.target])
  }
  const seen = new Set<string>()
  const stack = [...startIds]
  while (stack.length) {
    const id = stack.pop()!
    if (seen.has(id)) continue
    seen.add(id)
    for (const t of adj.get(id) ?? []) if (!seen.has(t)) stack.push(t)
  }
  return seen
}

export function validateGraph(graph: WorkflowGraph, ctx: ValidationContext = {}): Issue[] {
  const issues: Issue[] = []
  const nodeById = new Map(graph.nodes.map((n) => [n.id, n]))
  const push = (i: Issue) => issues.push(i)

  // 1. exactly one start
  const starts = graph.nodes.filter((n) => n.type === 'start')
  if (starts.length === 0) {
    push({ severity: 'error', code: 'no-start', message: 'Add a Start node: every workflow needs exactly one.' })
  } else if (starts.length > 1) {
    for (const s of starts) {
      push({
        severity: 'error', code: 'multiple-start', nodeId: s.id,
        message: `A workflow can only have one Start node (found ${starts.length}).`,
      })
    }
  }

  // 2. reachability (warning) + end presence (warning)
  if (starts.length > 0) {
    const reach = reachableFrom(graph, starts.map((s) => s.id))
    for (const n of graph.nodes) {
      if (!reach.has(n.id)) {
        push({ severity: 'warning', code: 'unreachable', nodeId: n.id, message: `"${n.name || 'Unnamed'}" is not reachable from Start.` })
      }
    }
  }
  if (graph.nodes.length > 0 && !graph.nodes.some((n) => n.type === 'end')) {
    push({ severity: 'warning', code: 'no-end', message: 'No End node: issues will never finish.' })
  }

  // 3. names unique + non-empty
  const byName = new Map<string, WorkflowNode[]>()
  for (const n of graph.nodes) {
    const trimmed = n.name.trim()
    if (!trimmed) {
      push({ severity: 'error', code: 'empty-name', nodeId: n.id, message: 'Node name cannot be empty.' })
      continue
    }
    const key = trimmed.toLowerCase()
    byName.set(key, [...(byName.get(key) ?? []), n])
  }
  for (const group of byName.values()) {
    if (group.length > 1) {
      for (const n of group) {
        push({ severity: 'error', code: 'duplicate-name', nodeId: n.id, message: `Name "${n.name.trim()}" is used by ${group.length} nodes. Names must be unique.` })
      }
    }
  }

  // 4. required fields
  const checkById = ctx.checks ? new Map(ctx.checks.map((c) => [c.id, c])) : null
  for (const n of graph.nodes) {
    const label = n.name.trim() || 'Unnamed'
    if (n.type === 'agent' && !n.agent) {
      push({ severity: 'error', code: 'agent-missing', nodeId: n.id, message: `"${label}" has no agent selected.` })
    }
    if (n.type === 'check') {
      // a check kind follows the repo profile: there is no script to look up
      if (n.check_kind) continue
      if (n.check_id == null) {
        push({ severity: 'error', code: 'check-missing', nodeId: n.id, message: `"${label}" has no check script selected.` })
      } else if (checkById) {
        const c = checkById.get(n.check_id)
        if (!c) push({ severity: 'error', code: 'check-unknown', nodeId: n.id, message: `"${label}" points to a check that does not exist.` })
        else if (c.missing) push({ severity: 'error', code: 'check-file-missing', nodeId: n.id, message: `"${label}" uses a check script whose file is missing.` })
      }
    }
  }

  // 4b. PR-feedback entry point must be an existing agent/check node
  for (const s of starts) {
    const target = s.feedback_target
    if (!target) continue
    const t = nodeById.get(target)
    if (!t) {
      push({ severity: 'error', code: 'feedback-target', nodeId: s.id, message: `"${s.name.trim() || 'Start'}": the PR feedback node no longer exists. Pick another one.` })
    } else if (t.type !== 'agent' && t.type !== 'check') {
      push({ severity: 'error', code: 'feedback-target', nodeId: s.id, message: `"${s.name.trim() || 'Start'}": PR feedback must start at an agent or check node, not "${t.name}".` })
    }
  }

  // 6 + 7. edges: valid outcomes, duplicate edges, end has no outputs, dangling
  const seenOutcome = new Set<string>()
  for (const e of graph.edges) {
    const src = nodeById.get(e.source)
    const tgt = nodeById.get(e.target)
    if (!src || !tgt) {
      push({ severity: 'error', code: 'dangling-edge', edgeId: e.id, message: 'Connection points to a node that no longer exists.' })
      continue
    }
    if (src.type === 'end') {
      push({ severity: 'error', code: 'end-output', edgeId: e.id, nodeId: src.id, message: `End node "${src.name}" cannot have outgoing connections.` })
      continue
    }
    if (!NODE_OUTCOMES[src.type].includes(e.outcome)) {
      push({
        severity: 'error', code: 'bad-outcome', edgeId: e.id,
        message: `"${src.name}" cannot emit "${e.outcome}" (valid: ${NODE_OUTCOMES[src.type].join(', ')}).`,
      })
    }
    if (src.type === 'agent' && ctx.agents) {
      const explicit = explicitRole(src, ctx.agents)
      if ((e.outcome === 'research' || e.outcome === 'ask' || e.outcome === 'deep') && explicit !== 'planner') {
        push({
          severity: 'error', code: 'bad-outcome', edgeId: e.id, nodeId: src.id,
          message: `"${src.name}" cannot emit "${e.outcome}": only an agent whose role is planner can.`,
        })
      }
      if (e.outcome === 'no_changes' && resolveRole(graph, src, ctx.agents) !== 'coder') {
        push({
          severity: 'error', code: 'bad-outcome', edgeId: e.id, nodeId: src.id,
          message: `"${src.name}" cannot emit "no_changes": only a coder agent can.`,
        })
      }
    }
    if (e.outcome === 'research' && tgt.type !== 'research') {
      push({ severity: 'error', code: 'bad-outcome', edgeId: e.id, message: `"${src.name}" research connection must go to a Research node, not "${tgt.name}".` })
    }
    if (e.outcome === 'ask' && tgt.type !== 'review') {
      push({ severity: 'error', code: 'bad-outcome', edgeId: e.id, message: `"${src.name}" ask connection must go to a User review node, not "${tgt.name}".` })
    }
    // several edges per outcome = parallel fan-out (allowed); the same source/outcome/target twice is a mistake
    const key = `${e.source}:${e.outcome}:${e.target}`
    if (seenOutcome.has(key)) {
      push({ severity: 'error', code: 'duplicate-edge', edgeId: e.id, nodeId: src.id, message: `"${src.name}" has two "${e.outcome}" connections to "${tgt.name}".` })
    } else seenOutcome.add(key)
  }

  // 5. required outgoing edges
  for (const n of graph.nodes) {
    const outs = new Set(graph.edges.filter((e) => e.source === n.id).map((e) => e.outcome))
    const label = n.name.trim() || 'Unnamed'
    if (n.type === 'join') {
      const inputs = new Set(graph.edges.filter((e) => e.target === n.id).map((e) => e.source))
      if (inputs.size < 2) {
        push({ severity: 'warning', code: 'join-inputs', nodeId: n.id, message: `"${label}" joins ${inputs.size} branch${inputs.size === 1 ? '' : 'es'}; connect at least two parallel branches.` })
      }
    }
    if (n.type === 'check' || n.type === 'join') {
      for (const o of ['pass', 'fail'] as const) {
        if (!outs.has(o)) push({ severity: 'error', code: 'missing-edge', nodeId: n.id, message: `"${label}" needs a "${o}" connection.` })
      }
    } else if (n.type === 'agent' || n.type === 'start' || n.type === 'research') {
      if (!outs.has('done')) push({ severity: 'error', code: 'missing-edge', nodeId: n.id, message: `"${label}" needs a "done" connection.` })
    } else if (n.type === 'review' || n.type === 'studio' || n.type === 'net') {
      if (!outs.has('answered')) push({ severity: 'error', code: 'missing-edge', nodeId: n.id, message: `"${label}" needs an "answered" connection.` })
    }
    if (n.type === 'research') {
      const bad = graph.edges.some((e) => {
        if (e.target !== n.id) return false
        const s = nodeById.get(e.source)
        return !(s?.type === 'agent' && e.outcome === 'research')
      })
      if (bad) {
        push({ severity: 'warning', code: 'research-input', nodeId: n.id, message: `"${label}" is reached by a connection other than a Planner "research" one, so it gets no questions.` })
      }
    }
  }

  return issues
}

export function countIssues(issues: Issue[]): { errors: number; warnings: number } {
  let errors = 0
  let warnings = 0
  for (const i of issues) {
    if (i.severity === 'error') errors++
    else warnings++
  }
  return { errors, warnings }
}

/** Issues grouped per node / edge, for badges. */
export function issueIndex(issues: Issue[]) {
  const nodes = new Map<string, Issue[]>()
  const edges = new Map<string, Issue[]>()
  for (const i of issues) {
    if (i.nodeId) nodes.set(i.nodeId, [...(nodes.get(i.nodeId) ?? []), i])
    if (i.edgeId) edges.set(i.edgeId, [...(edges.get(i.edgeId) ?? []), i])
  }
  return { nodes, edges }
}

export function worst(issues: Issue[] | undefined): Severity | null {
  if (!issues?.length) return null
  return issues.some((i) => i.severity === 'error') ? 'error' : 'warning'
}
