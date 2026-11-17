import { NODE_OUTCOMES } from '@/lib/api/types'
import type { Factory, FactoryNode, Outcome } from '@/lib/api/types'

export const OUTCOME_LABEL: Record<Outcome, string> = { done: 'done', pass: 'pass', fail: 'fail' }

export function outcomesFor(node: Pick<FactoryNode, 'type'> | undefined): Outcome[] {
  return node ? NODE_OUTCOMES[node.type] : []
}

export type ConnectionCheck = { ok: true } | { ok: false; reason: string }

/**
 * Outcomes `sourceId` can still emit. Several edges may share an outcome (parallel fan-out), so every outcome of
 * the source stays available. `ignoreEdgeId` is kept for call sites that re-assign an existing edge.
 */
export function freeOutcomes(factory: Factory, sourceId: string, _ignoreEdgeId?: string): Outcome[] {
  return outcomesFor(factory.nodes.find((n) => n.id === sourceId))
}

/** Whether a new edge source --outcome--> target is permitted. Cycles and self-loops are allowed. */
export function canConnect(
  factory: Factory,
  sourceId: string,
  outcome: Outcome | null | undefined,
  targetId: string,
  ignoreEdgeId?: string,
): ConnectionCheck {
  const src = factory.nodes.find((n) => n.id === sourceId)
  const tgt = factory.nodes.find((n) => n.id === targetId)
  if (!src || !tgt) return { ok: false, reason: 'Unknown node' }
  if (src.type === 'end') return { ok: false, reason: 'End nodes have no outputs' }
  if (!outcome || !NODE_OUTCOMES[src.type].includes(outcome)) {
    return { ok: false, reason: `${src.type} nodes cannot emit "${outcome ?? ''}"` }
  }
  const dup = factory.edges.some(
    (e) => e.source === sourceId && e.outcome === outcome && e.target === targetId && e.id !== ignoreEdgeId,
  )
  if (dup) return { ok: false, reason: `"${outcome}" is already connected to "${tgt.name}"` }
  return { ok: true }
}

/** Outcomes of source that could legally connect to target. */
export function connectableOutcomes(factory: Factory, sourceId: string, targetId: string): Outcome[] {
  return freeOutcomes(factory, sourceId).filter((o) => canConnect(factory, sourceId, o, targetId).ok)
}

/** Valid targets for source/outcome. */
export function connectableTargets(factory: Factory, sourceId: string, outcome: Outcome): FactoryNode[] {
  // Start is the entry point: offering it as a target in pickers would only create odd loops.
  return factory.nodes.filter((n) => n.type !== 'start' && canConnect(factory, sourceId, outcome, n.id).ok)
}
