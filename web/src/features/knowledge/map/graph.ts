import type { Edge, Node } from '@xyflow/react'
import type { BrainMap } from '@/lib/api/types'
import { inFocus, neighbourhood, ALL_KINDS, type Focus } from './focus'
import { layoutMap } from './layout'
import { layoutWhole } from './layoutWhole'
import type { ClusterNodeData, NoteNodeData } from './NoteNode'
import type { BubbleData } from './Bubble'
import { layoutOverview } from './overview'
import { healthOf } from './health'
import { derivedEdges, togetherStroke, type DerivedEdge } from './edges'
import { BOX, MANY_EDGES, clusterOf, repoOf } from './style'

export type MapNode = Node<NoteNodeData, 'note'> | Node<ClusterNodeData, 'cluster'> | Node<BubbleData, 'bubble'>

/** The boxes and labels: the one repo's layout (saved positions win), or in the whole-brain scope every repo as a cluster. */
function layoutNodes(map: BrainMap): MapNode[] {
  if (map.scope === 'whole') {
    const layout = layoutWhole(map.notes)
    return [
      ...layout.blocks.map((b): MapNode => ({
        id: `cluster:${b.key}`, type: 'cluster', position: { x: b.x, y: b.y }, width: b.w, height: 40,
        data: { cluster: b.cluster, count: b.count, ...(b.kind === 'repo' ? { label: b.label } : {}), color: b.color, level: b.kind },
        draggable: false, selectable: false, focusable: false, zIndex: 0,
      })),
      ...map.notes.map((n): MapNode => ({
        id: n.id, type: 'note', position: layout.positions[n.id], width: BOX[layout.sizes[n.id]].w, height: BOX[layout.sizes[n.id]].h,
        data: { note: n, size: layout.sizes[n.id] }, zIndex: 1, draggable: false,
      })),
    ]
  }
  const layout = layoutMap(map.notes, map.positions)
  const flagged = (c: string, k: 'stale' | 'broken') => map.notes.filter((n) => clusterOf(n) === c && !n.is_hub && healthOf(n).includes(k)).length
  return [
    ...layout.blocks.filter((b) => b.cluster !== 'hub').map((b): MapNode => ({
      id: `cluster:${b.cluster}`, type: 'cluster', position: { x: b.x, y: b.y }, width: b.w, height: b.h,
      data: { cluster: b.cluster, count: b.count, frame: true, stale: flagged(b.cluster, 'stale'), broken: flagged(b.cluster, 'broken') }, draggable: false, selectable: false, focusable: false, zIndex: 0,
    })),
    ...map.notes.map((n): MapNode => {
      const size = layout.sizes[n.id]
      return {
        id: n.id, type: 'note', position: layout.positions[n.id], width: BOX[size].w, height: BOX[size].h,
        data: { note: n, size }, zIndex: 1,
      }
    }),
  ]
}

/** `focus`: only the lines in reach of the focused note are drawn, of every kind whatever the edge toggles say. */
export function buildGraph(map: BrainMap, derivedIn: DerivedEdge[] = [], focus: Focus | null = null): { nodes: MapNode[]; edges: Edge[] } {
  const nodes = layoutNodes(map)
  const reach = focus ? neighbourhood(map, focus.id, focus.hops) : null
  const derived = focus ? derivedEdges(map, ALL_KINDS).filter((d) => inFocus(reach!, focus.hops, d.a, d.b)) : derivedIn
  const ids = new Set(map.notes.map((n) => n.id))
  const seen = new Set<string>()
  const links = map.links.filter((l) => {
    const key = `${l.src}\n${l.dst}`
    if (l.broken || l.src === l.dst || !ids.has(l.src) || !ids.has(l.dst) || seen.has(key)) return false
    seen.add(key)
    return !reach || inFocus(reach, focus!.hops, l.src, l.dst)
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


/** The opening view: one circle per cluster (per repo in the whole brain, or after opening one repo of it) and the link counts between them. */
export function buildOverviewGraph(map: BrainMap, repo: string | null = null): { nodes: MapNode[]; edges: Edge[] } {
  const whole = map.scope === 'whole' && repo === null
  const notes = repo === null ? map.notes : map.notes.filter((n) => repoOf(n) === repo)
  const ov = layoutOverview(notes, map.links, { whole, repo: repo ?? map.repo })
  const nodes = ov.circles.map((c): MapNode => ({
    id: `bubble:${c.key}`, type: 'bubble', position: { x: c.x - c.r, y: c.y - c.r }, width: c.r * 2, height: c.r * 2,
    data: { circle: c, whole }, draggable: false, selectable: false, zIndex: 1,
  }))
  const edges: Edge[] = ov.edges.map((e) => ({
    id: `count:${e.id}`, source: `bubble:${e.a}`, target: `bubble:${e.b}`, type: 'link', data: { kind: 'link', count: e.count },
    selectable: false, focusable: false, zIndex: 0,
  }))
  return { nodes, edges }
}
