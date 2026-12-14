import type { BrainMapNote, BrainMapPosition } from '@/lib/api/types'
import { BOX, CLUSTERS, boxSize, clusterOf, type BoxSize, type Cluster } from './style'

const CELL_W = 280
const CELL_H = 110
const LABEL_H = 48
const GAP = 60

export interface ClusterBlock { cluster: Cluster; x: number; y: number; w: number; count: number }
export interface MapLayout {
  /** top-left position of every box (saved positions win over the automatic ones) */
  positions: Record<string, BrainMapPosition>
  sizes: Record<string, BoxSize>
  /** the label above each cluster (not the hub) */
  blocks: ClusterBlock[]
}

/** _hub in the middle, one block per type on a ring around it, the notes of a block in a grid sorted by id (the same
 *  notes always land in the same places). */
export function layoutMap(notes: BrainMapNote[], saved: Record<string, BrainMapPosition> = {}): MapLayout {
  const groups = new Map<Cluster, BrainMapNote[]>()
  let hub: BrainMapNote | undefined
  for (const n of [...notes].sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))) {
    let c = clusterOf(n)
    if (c === 'hub') {
      if (!hub) { hub = n; continue }
      c = 'note' // a second hub is just a note
    }
    groups.set(c, [...(groups.get(c) ?? []), n])
  }
  const positions: Record<string, BrainMapPosition> = {}
  const sizes: Record<string, BoxSize> = {}
  for (const n of notes) sizes[n.id] = boxSize(n)
  if (hub) positions[hub.id] = { x: -BOX[sizes[hub.id]].w / 2, y: -BOX[sizes[hub.id]].h / 2 }

  const order = CLUSTERS.filter((c) => groups.has(c))
  const dims = order.map((c) => {
    const n = groups.get(c)!.length
    const cols = Math.max(1, Math.ceil(Math.sqrt(n * 1.8)))
    const rows = Math.ceil(n / cols)
    const w = cols * CELL_W
    const h = rows * CELL_H + LABEL_H
    return { c, cols, w, h }
  })
  const k = dims.length
  const angles = dims.map((_, i) => -Math.PI / 2 + (2 * Math.PI * i) / k)
  const hubBox = BOX[3]
  /** how far a rectangle reaches from its centre along a direction */
  const reach = (w: number, h: number, a: number) => Math.min(w / 2 / (Math.abs(Math.cos(a)) || 1e-9), h / 2 / (Math.abs(Math.sin(a)) || 1e-9))
  // the nearest ring that clears the hub, then pushed out until no two blocks (and the hub) touch
  let ring = 0
  dims.forEach((d, i) => { ring = Math.max(ring, (hub ? reach(hubBox.w, hubBox.h, angles[i]) : 0) + reach(d.w, d.h, angles[i]) + GAP) })
  const centres = (r: number) => dims.map((_, i) => (k === 1 ? { x: r, y: 0 } : { x: Math.cos(angles[i]) * r, y: Math.sin(angles[i]) * r }))
  const clear = (r: number) => {
    const c = centres(r)
    const rects = dims.map((d, i) => ({ x: c[i].x - d.w / 2 - GAP / 2, y: c[i].y - d.h / 2 - GAP / 2, w: d.w + GAP, h: d.h + GAP }))
    if (hub) rects.push({ x: -hubBox.w / 2 - GAP / 2, y: -hubBox.h / 2 - GAP / 2, w: hubBox.w + GAP, h: hubBox.h + GAP })
    return rects.every((a, i) => rects.every((b, j) => i >= j || a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y))
  }
  for (let i = 0; i < 200 && !clear(ring); i++) ring *= 1.05
  const placed = centres(ring)
  const blocks: ClusterBlock[] = []
  dims.forEach((d, i) => {
    const { x: cx, y: cy } = placed[i]
    const left = cx - d.w / 2
    const top = cy - d.h / 2
    const list = groups.get(d.c)!
    blocks.push({ cluster: d.c, x: left, y: top, w: d.w, count: list.length })
    list.forEach((n, idx) => {
      const col = idx % d.cols
      const row = Math.floor(idx / d.cols)
      const box = BOX[sizes[n.id]]
      positions[n.id] = {
        x: Math.round(left + col * CELL_W + (CELL_W - box.w) / 2),
        y: Math.round(top + LABEL_H + row * CELL_H + (CELL_H - box.h) / 2),
      }
    })
  })
  for (const n of notes) {
    const s = saved[n.id]
    if (s) positions[n.id] = s
  }
  return { positions, sizes, blocks }
}
