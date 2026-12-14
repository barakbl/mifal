import type { Edge, Node } from '@xyflow/react'
import type { BrainMap } from '@/lib/api/types'
import { layoutMap } from './layout'
import type { ClusterNodeData, NoteNodeData } from './NoteNode'
import { togetherStroke, type DerivedEdge } from './edges'
import { BOX, MANY_EDGES } from './style'

export type MapNode = Node<NoteNodeData, 'note'> | Node<ClusterNodeData, 'cluster'>

export function buildGraph(map: BrainMap, derived: DerivedEdge[] = []): { nodes: MapNode[]; edges: Edge[] } {
  const layout = layoutMap(map.notes, map.positions)
  const nodes: MapNode[] = [
    ...layout.blocks.filter((b) => b.cluster !== 'hub').map((b): MapNode => ({
      id: `cluster:${b.cluster}`, type: 'cluster', position: { x: b.x, y: b.y }, width: b.w, height: 40,
      data: { cluster: b.cluster, count: b.count }, draggable: false, selectable: false, focusable: false, zIndex: 0,
    })),
    ...map.notes.map((n): MapNode => {
      const size = layout.sizes[n.id]
      return {
        id: n.id, type: 'note', position: layout.positions[n.id], width: BOX[size].w, height: BOX[size].h,
        data: { note: n, size }, zIndex: 1,
      }
    }),
  ]
  const ids = new Set(map.notes.map((n) => n.id))
  const seen = new Set<string>()
  const links = map.links.filter((l) => {
    const key = `${l.src}\n${l.dst}`
    if (l.broken || l.src === l.dst || !ids.has(l.src) || !ids.has(l.dst) || seen.has(key)) return false
    seen.add(key)
    return true
  })
  const edges: Edge[] = links.map((l) => ({
    id: `${l.src}->${l.dst}`, source: l.src, target: l.dst, type: 'link', data: { kind: 'link', many: links.length > MANY_EDGES },
    selectable: false, focusable: false, zIndex: 0,
  }))
  const heaviest = Math.max(1, ...derived.filter((d) => d.kind === 'together').map((d) => d.weight))
  const extra: Edge[] = derived.map((d) => ({
    id: d.id, source: d.a, target: d.b, type: 'link', zIndex: 0, selectable: false, focusable: false,
    data: { kind: d.kind, weight: d.weight, stroke: d.kind === 'together' ? togetherStroke(d.weight, heaviest) : undefined, many: derived.length + links.length > MANY_EDGES },
  }))
  return { nodes, edges: [...edges, ...extra] }
}

