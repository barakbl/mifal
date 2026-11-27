import type ELK from 'elkjs/lib/elk.bundled.js'
import type { WorkflowGraph, Position } from '@/lib/api/types'
import { GRID, NODE_WIDTH, snap } from './mapping'

export interface LayoutOptions {
  nodeSize?: (id: string) => { width: number; height: number } | undefined
  spacingX?: number
  spacingY?: number
}

export function nodeHeightFor(type: string): number {
  // header (61) + body chip (52) + outcome rows (32 each)
  return type === 'check' || type === 'join' ? 177 : type === 'end' || type === 'prod_verify' ? 113 : 145
}

/** Edge ids that close a cycle in a DFS from the start node(s): these are "back-edges" (retry loops). */
export function findBackEdges(graph: WorkflowGraph): Set<string> {
  const out = new Map<string, { id: string; target: string }[]>()
  for (const e of graph.edges) {
    const l = out.get(e.source)
    if (l) l.push({ id: e.id, target: e.target })
    else out.set(e.source, [{ id: e.id, target: e.target }])
  }
  const state = new Map<string, 1 | 2>() // 1 = on stack, 2 = done
  const back = new Set<string>()
  const visit = (root: string) => {
    if (state.has(root)) return
    // iterative DFS
    const stack: { id: string; i: number }[] = [{ id: root, i: 0 }]
    state.set(root, 1)
    while (stack.length) {
      const top = stack[stack.length - 1]
      const edges = out.get(top.id) ?? []
      if (top.i >= edges.length) {
        state.set(top.id, 2)
        stack.pop()
        continue
      }
      const e = edges[top.i++]
      const st = state.get(e.target)
      if (st === 1) back.add(e.id)
      else if (st === undefined) {
        state.set(e.target, 1)
        stack.push({ id: e.target, i: 0 })
      }
    }
  }
  for (const n of graph.nodes) if (n.type === 'start') visit(n.id)
  for (const n of graph.nodes) visit(n.id)
  return back
}

let elk: InstanceType<typeof ELK> | null = null

/**
 * Layered left-to-right layout. Cycles are handled by dropping DFS back-edges from the layout graph (they are drawn as
 * looping edges), so the main flow always runs left to right. Self-loops are ignored.
 * Returns grid-snapped positions keyed by node id, anchored to the current top-left of the graph.
 */
export async function computeLayout(graph: WorkflowGraph, opts: LayoutOptions = {}): Promise<Record<string, Position>> {
  if (!graph.nodes.length) return {}
  // elkjs is ~1.5 MB: load it the first time a layout is requested
  elk ??= new (await import('elkjs/lib/elk.bundled.js')).default()
  const ids = new Set(graph.nodes.map((n) => n.id))
  const back = findBackEdges(graph)
  const elkGraph = {
    id: "root",
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'RIGHT',
      'elk.layered.spacing.nodeNodeBetweenLayers': String(opts.spacingX ?? 176),
      'elk.spacing.nodeNode': String(opts.spacingY ?? 64),
      'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
      'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
      'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
      'elk.separateConnectedComponents': 'true',
      'elk.spacing.componentComponent': '64',
    },
    children: graph.nodes.map((n) => {
      const size = opts.nodeSize?.(n.id)
      return { id: n.id, width: size?.width ?? NODE_WIDTH, height: size?.height ?? nodeHeightFor(n.type) }
    }),
    edges: graph.edges
      .filter((e) => !back.has(e.id) && e.source !== e.target && ids.has(e.source) && ids.has(e.target))
      .map((e) => ({ id: e.id, sources: [e.source], targets: [e.target] })),
  }
  const out = await elk.layout(elkGraph)
  const raw = new Map<string, Position>()
  for (const c of out.children ?? []) raw.set(c.id, { x: c.x ?? 0, y: c.y ?? 0 })
  // anchor to the current top-left so the graph doesn't jump away
  const minX = Math.min(...graph.nodes.map((n) => n.position.x))
  const minY = Math.min(...graph.nodes.map((n) => n.position.y))
  const rminX = Math.min(...[...raw.values()].map((p) => p.x))
  const rminY = Math.min(...[...raw.values()].map((p) => p.y))
  const result: Record<string, Position> = {}
  for (const n of graph.nodes) {
    const p = raw.get(n.id) ?? n.position
    result[n.id] = { x: snap(p.x - rminX + minX, GRID), y: snap(p.y - rminY + minY, GRID) }
  }
  return result
}
