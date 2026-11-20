import type { Edge, Node } from '@xyflow/react'
import type { WorkflowGraph, Outcome, Position } from '@/lib/api/types'
import type { WorkflowEdge, WorkflowNode } from './graph-types'
import type { DiffMark } from '../lib/diff'
import type { Severity } from './validation'

export const NODE_WIDTH = 272
export const GRID = 16
/**
 * fitView padding per side. Note: React Flow reads a bare number as *pixels*, so it must be a `%` (or `px`) string.
 * Kept small so long flows still fit at a usable zoom.
 */
export const FIT_PADDING = '6%' as const

export interface FlowNodeData extends Record<string, unknown> {
  node: WorkflowNode
  severity: Severity | null
  issues: string[]
  /** outcomes that already have an edge */
  usedOutcomes: Outcome[]
  /** compare view: how this node differs from the base version */
  diff?: DiffMark
}
export interface FlowEdgeData extends Record<string, unknown> {
  edge: WorkflowEdge
  severity: Severity | null
  issues: string[]
  diff?: DiffMark
}
export type FlowNode = Node<FlowNodeData, 'workflow'>
export type FlowEdge = Edge<FlowEdgeData, 'outcome'>

export function toFlowNodes(
  graph: WorkflowGraph,
  selected: ReadonlySet<string>,
  issuesByNode: ReadonlyMap<string, { severity: Severity; message: string }[]>,
  measured?: ReadonlyMap<string, { width: number; height: number }>,
  marks?: ReadonlyMap<string, DiffMark>,
): FlowNode[] {
  return graph.nodes.map((node) => {
    const issues = issuesByNode.get(node.id) ?? []
    const m = measured?.get(node.id)
    return {
      id: node.id,
      type: 'workflow',
      position: node.position,
      selected: selected.has(node.id),
      selectable: marks?.get(node.id) !== 'removed',
      width: undefined,
      measured: m,
      data: {
        node,
        severity: issues.length ? (issues.some((i) => i.severity === 'error') ? 'error' : 'warning') : null,
        issues: issues.map((i) => i.message),
        usedOutcomes: graph.edges.filter((e) => e.source === node.id).map((e) => e.outcome),
        diff: marks?.get(node.id),
      },
    }
  })
}

export function toFlowEdges(
  graph: WorkflowGraph,
  selected: ReadonlySet<string>,
  issuesByEdge: ReadonlyMap<string, { severity: Severity; message: string }[]>,
  marks?: ReadonlyMap<string, DiffMark>,
): FlowEdge[] {
  return graph.edges.map((edge) => {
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
        diff: marks?.get(edge.id),
      },
    }
  })
}

/** Inverse mapping, used for round-trip tests and for reading back from React Flow. */
export function fromFlow(
  base: WorkflowGraph,
  nodes: Pick<FlowNode, 'id' | 'position' | 'data'>[],
  edges: Pick<FlowEdge, 'id' | 'data'>[],
): WorkflowGraph {
  return {
    ...base,
    nodes: nodes.map((n) => ({ ...n.data.node, position: { ...n.position } })),
    edges: edges.map((e) => ({ ...e.data!.edge })),
  }
}

export const snap = (v: number, step = GRID) => Math.round(v / step) * step
export const snapPos = (p: Position, step = GRID): Position => ({ x: snap(p.x, step), y: snap(p.y, step) })
