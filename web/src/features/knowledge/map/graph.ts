import type { Edge, Node } from '@xyflow/react'
import type { BrainMap, HealthKey } from '@/lib/api/types'
import { matchesHealth } from './health'
import { layoutMap } from './layout'
import type { ClusterNodeData, NoteNodeData } from './NoteNode'
import { BOX, MANY_EDGES } from './style'

export type MapNode = Node<NoteNodeData, 'note'> | Node<ClusterNodeData, 'cluster'>

/** `health` is the filter: notes that do not match are dimmed (not hidden: the layout and the fit stay put). */
export function buildGraph(map: BrainMap, health: ReadonlySet<HealthKey> = new Set()): { nodes: MapNode[]; edges: Edge[] } {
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
        data: { note: n, size, dimmed: !matchesHealth(n, health) }, zIndex: 1,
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
  const dimmed = new Set(map.notes.filter((n) => !matchesHealth(n, health)).map((n) => n.id))
  const edges: Edge[] = links.map((l) => ({
    id: `${l.src}->${l.dst}`, source: l.src, target: l.dst, type: 'link',
    data: { many: links.length > MANY_EDGES, dimmed: dimmed.has(l.src) && dimmed.has(l.dst) },
    selectable: false, focusable: false, zIndex: 0,
  }))
  return { nodes, edges }
}

