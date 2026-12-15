import type { BrainMapNote, BrainMapPosition } from '@/lib/api/types'
import { placeOnRing } from './ring'
import { BOX, CLUSTERS, boxSize, clusterOf, repoOf, SHARED_REPO, type BoxSize, type Cluster } from './style'

const CELL_W = 280
const CELL_H = 124
const LABEL_H = 48
const GAP = 120
/** A repo with more notes than this is drawn as sub-blocks by type, so 300 notes stay readable. */
export const BIG_REPO = 80

export interface WholeBlock {
  key: string
  kind: 'repo' | 'type'
  label: string
  /** the type of a `type` block */
  cluster: Cluster
  /** the colour slot of the repo (see `repoColor`) */
  color: number
  x: number
  y: number
  w: number
  count: number
}
export interface WholeLayout {
  positions: Record<string, BrainMapPosition>
  sizes: Record<string, BoxSize>
  blocks: WholeBlock[]
}

interface Grid { cols: number; w: number; h: number; notes: BrainMapNote[] }
const byId = (a: BrainMapNote, b: BrainMapNote) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)
const grid = (notes: BrainMapNote[]): Grid => {
  const cols = Math.max(1, Math.ceil(Math.sqrt(notes.length * 1.8)))
  return { cols, w: cols * CELL_W, h: Math.ceil(notes.length / cols) * CELL_H + LABEL_H, notes }
}

/** Sub-blocks (one per type) packed in rows no wider than about the square root of their area. */
function shelves(subs: { c: Cluster; g: Grid }[]) {
  const area = subs.reduce((s, x) => s + x.g.w * x.g.h, 0)
  const width = Math.max(Math.ceil(Math.sqrt(area) * 1.4), ...subs.map((x) => x.g.w))
  const out: { c: Cluster; g: Grid; x: number; y: number }[] = []
  let x = 0
  let y = 0
  let rowH = 0
  for (const s of subs) {
    if (x > 0 && x + s.g.w > width) { x = 0; y += rowH + GAP / 2; rowH = 0 }
    out.push({ ...s, x, y })
    x += s.g.w + GAP / 2
    rowH = Math.max(rowH, s.g.h)
  }
  return { out, w: Math.max(...out.map((s) => s.x + s.g.w)), h: y + rowH }
}

/** Every repo as a cluster: one block per repo on a ring (the shared topics last), the notes of a block in a grid
 *  sorted by type then id; a big repo is split into one sub-block per type. The same notes always land in the same
 *  places. Saved positions are not used. */
export function layoutWhole(notes: BrainMapNote[]): WholeLayout {
  const repos = new Map<string, BrainMapNote[]>()
  for (const n of [...notes].sort(byId)) repos.set(repoOf(n), [...(repos.get(repoOf(n)) ?? []), n])
  const names = [...repos.keys()].sort((a, b) => (a === SHARED_REPO ? 1 : b === SHARED_REPO ? -1 : a < b ? -1 : a > b ? 1 : 0))
  const sizes: Record<string, BoxSize> = {}
  for (const n of notes) sizes[n.id] = boxSize(n)

  const typeOrder = (list: BrainMapNote[]) => {
    const by = new Map<Cluster, BrainMapNote[]>()
    for (const n of list) by.set(clusterOf(n), [...(by.get(clusterOf(n)) ?? []), n])
    return CLUSTERS.filter((c) => by.has(c)).map((c) => ({ c, list: by.get(c)! }))
  }
  const repoBlocks = names.map((name) => {
    const list = repos.get(name)!
    if (list.length <= BIG_REPO) {
      const g = grid(typeOrder(list).flatMap((t) => t.list))
      return { name, w: g.w, h: g.h + LABEL_H, subs: null, g }
    }
    const sh = shelves(typeOrder(list).map((t) => ({ c: t.c, g: grid(t.list) })))
    return { name, w: sh.w, h: sh.h + LABEL_H, subs: sh.out, g: null }
  })
  const centres = repoBlocks.length === 1 ? [{ x: 0, y: 0 }] : placeOnRing(repoBlocks, GAP)
  const positions: Record<string, BrainMapPosition> = {}
  const blocks: WholeBlock[] = []
  const put = (g: Grid, left: number, top: number) => g.notes.forEach((n, idx) => {
    const box = BOX[sizes[n.id]]
    positions[n.id] = {
      x: Math.round(left + (idx % g.cols) * CELL_W + (CELL_W - box.w) / 2),
      y: Math.round(top + LABEL_H + Math.floor(idx / g.cols) * CELL_H + (CELL_H - box.h) / 2),
    }
  })
  repoBlocks.forEach((b, i) => {
    const left = centres[i].x - b.w / 2
    const top = centres[i].y - b.h / 2
    const count = repos.get(b.name)!.length
    const color = b.name === SHARED_REPO ? 5 : i % 5
    blocks.push({ key: `repo:${b.name}`, kind: 'repo', label: b.name, cluster: 'note', color, x: left, y: top, w: b.w, count })
    if (b.g) put(b.g, left, top + LABEL_H)
    for (const s of b.subs ?? []) {
      blocks.push({ key: `repo:${b.name}:${s.c}`, kind: 'type', label: '', cluster: s.c, color, x: left + s.x, y: top + LABEL_H + s.y, w: s.g.w, count: s.g.notes.length })
      put(s.g, left + s.x, top + LABEL_H + s.y)
    }
  })
  return { positions, sizes, blocks }
}
