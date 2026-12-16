import type { BrainMapNote, BrainMapPosition } from '@/lib/api/types'
import { placeOnRing } from './ring'
import { BOX, CLUSTERS, boxSize, clusterOf, type BoxSize, type Cluster } from './style'

const CELL_W = 280
const CELL_H = 124
const LABEL_H = 48
const GAP = 60
const PAD = 20

export interface Rect { x: number; y: number; w: number; h: number }

/** the frame around some boxes: their bounding box plus padding, with room for the label above */
export function frameOf(rects: Rect[]): Rect {
  const x0 = Math.min(...rects.map((r) => r.x))
  const y0 = Math.min(...rects.map((r) => r.y))
  const x1 = Math.max(...rects.map((r) => r.x + r.w))
  const y1 = Math.max(...rects.map((r) => r.y + r.h))
  return { x: x0 - PAD, y: y0 - LABEL_H, w: x1 - x0 + 2 * PAD, h: y1 - y0 + LABEL_H + PAD }
}

export interface ClusterBlock { cluster: Cluster; x: number; y: number; w: number; h: number; count: number }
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
  const placed = placeOnRing(dims, GAP, hub ? BOX[3] : undefined)
  const blocks: ClusterBlock[] = []
  dims.forEach((d, i) => {
    const { x: cx, y: cy } = placed[i]
    const left = cx - d.w / 2
    const top = cy - d.h / 2
    const list = groups.get(d.c)!
    blocks.push({ cluster: d.c, x: left, y: top, w: d.w, h: d.h, count: list.length })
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
  // a frame follows its notes once one of them was moved; the others keep the automatic frame
  for (const b of blocks) {
    const list = groups.get(b.cluster)!
    if (!list.some((n) => saved[n.id])) continue
    Object.assign(b, frameOf(list.map((n) => ({ ...positions[n.id], w: BOX[sizes[n.id]].w, h: BOX[sizes[n.id]].h }))))
  }
  return { positions, sizes, blocks }
}
