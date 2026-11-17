import type { Edge, Node } from '@xyflow/react'
import type { Factory, FactoryEdge, FactoryNode, Outcome, Position } from '@/lib/api/types'
import type { Severity } from './validation'

export const NODE_WIDTH = 272
export const GRID = 16
/**
 * fitView padding per side. Note: React Flow reads a bare number as *pixels*, so it must be a `%` (or `px`) string.
 * Kept small so long flows still fit at a usable zoom.
 */
export const FIT_PADDING = '6%' as const

export interface FlowNodeData extends Record<string, unknown> {
  node: FactoryNode
  severity: Severity | null
  issues: string[]
  /** outcomes that already have an edge */
  usedOutcomes: Outcome[]
}
export interface FlowEdgeData extends Record<string, unknown> {
  edge: FactoryEdge
  severity: Severity | null
  issues: string[]
}
export type FlowNode = Node<FlowNodeData, 'factory'>
export type FlowEdge = Edge<FlowEdgeData, 'outcome'>

export function toFlowNodes(
  factory: Factory,
  selected: ReadonlySet<string>,
  issuesByNode: ReadonlyMap<string, { severity: Severity; message: string }[]>,
  measured?: ReadonlyMap<string, { width: number; height: number }>,
): FlowNode[] {
  return factory.nodes.map((node) => {
    const issues = issuesByNode.get(node.id) ?? []
    const m = measured?.get(node.id)
    return {
      id: node.id,
      type: 'factory',
      position: node.position,
      selected: selected.has(node.id),
      width: undefined,
      measured: m,
      data: {
        node,
        severity: issues.length ? (issues.some((i) => i.severity === 'error') ? 'error' : 'warning') : null,
        issues: issues.map((i) => i.message),
        usedOutcomes: factory.edges.filter((e) => e.source === node.id).map((e) => e.outcome),
      },
    }
  })
}

export function toFlowEdges(
  factory: Factory,
  selected: ReadonlySet<string>,
  issuesByEdge: ReadonlyMap<string, { severity: Severity; message: string }[]>,
): FlowEdge[] {
  return factory.edges.map((edge) => {
    const issues = issuesByEdge.get(edge.id) ?? []
    return {
      id: edge.id,
      type: 'outcome',
      source: edge.source,
      target: edge.target,
      sourceHandle: edge.outcome,
      targetHandle: 'in',
      selected: selected.has(edge.id),
      interactionWidth: 28,
      data: {
        edge,
        severity: issues.length ? (issues.some((i) => i.severity === 'error') ? 'error' : 'warning') : null,
        issues: issues.map((i) => i.message),
      },
    }
  })
}

/** Inverse mapping, used for round-trip tests and for reading back from React Flow. */
export function fromFlow(
  base: Factory,
  nodes: Pick<FlowNode, 'id' | 'position' | 'data'>[],
  edges: Pick<FlowEdge, 'id' | 'data'>[],
): Factory {
  return {
    ...base,
    nodes: nodes.map((n) => ({ ...n.data.node, position: { ...n.position } })),
    edges: edges.map((e) => ({ ...e.data!.edge })),
  }
}

export const snap = (v: number, step = GRID) => Math.round(v / step) * step
export const snapPos = (p: Position, step = GRID): Position => ({ x: snap(p.x, step), y: snap(p.y, step) })
