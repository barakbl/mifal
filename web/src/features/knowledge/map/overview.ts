import type { BrainMapLink, BrainMapNote } from '@/lib/api/types'
import { BIG_REPO } from './layoutWhole'
import { healthOf } from './health'
import { placeOnRing } from './ring'
import { CLUSTERS, SHARED_REPO, clusterOf, repoOf, type Cluster } from './style'

/** One circle of the cluster overview: the hub, a type of the repo, or in the whole brain a repo (the shared topics in the middle). */
export interface Circle {
  /** `hub`, a type, or `repo:<name>` */
  key: string
  kind: 'hub' | 'cluster' | 'repo'
  cluster: Cluster
  label: string
  /** the second line of the middle circle ("acme/app", "N notes") */
  sub?: string
  repo?: string
  /** the colour slot of a repo (see `repoColor`) */
  color: number
  /** the centre */
  x: number
  y: number
  r: number
  /** the notes in it, the hub not counted */
  count: number
  stale: number
  pending: number
  broken: number
  never: number
  /** a big repo shows how many types it has */
  clusters?: number
  middle: boolean
}
export interface OverviewEdge { id: string; a: string; b: string; count: number }
export interface Overview { circles: Circle[]; edges: OverviewEdge[] }

const GAP = 44
/** The circles grow with their notes, up to `MAX_R` (a big cluster); the health lines may spill below a circle. */
export const MAX_R = 92
export const HUB_R = 60
export const radiusOf = (count: number) => Math.round(Math.min(MAX_R, 46 + 5 * Math.sqrt(count)))

const byKey = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0)

/** The circle a note belongs to. */
export function circleKey(n: BrainMapNote, whole: boolean): string {
  if (whole) return `repo:${repoOf(n)}`
  return n.is_hub ? 'hub' : clusterOf(n)
}

/** The hub (or in the whole brain the shared topics) in the middle, a circle per type (per repo) around it; the lines
 *  between circles count the links between their notes (broken links and links inside one circle are left out). */
export function layoutOverview(notes: BrainMapNote[], links: BrainMapLink[], opts: { whole: boolean; repo?: string }): Overview {
  const whole = opts.whole
  const groups = new Map<string, BrainMapNote[]>()
  const keyOf = new Map<string, string>()
  for (const n of notes) {
    const k = circleKey(n, whole)
    keyOf.set(n.id, k)
    groups.set(k, [...(groups.get(k) ?? []), n])
  }
  const keys = whole
    ? [...groups.keys()].sort((a, b) => (a === `repo:${SHARED_REPO}` ? 1 : b === `repo:${SHARED_REPO}` ? -1 : byKey(a, b)))
    : [...CLUSTERS.filter((c) => c !== 'hub' && groups.has(c)) as string[], ...(groups.has('hub') ? ['hub'] : [])]
  const middleKey = whole ? (groups.has(`repo:${SHARED_REPO}`) ? `repo:${SHARED_REPO}` : null) : groups.has('hub') ? 'hub' : null
  const around = keys.filter((k) => k !== middleKey)

  const circle = (k: string, i: number): Circle => {
    const list = groups.get(k)!
    const body = list.filter((n) => !n.is_hub)
    const count = body.length
    const flag = (f: string) => body.filter((n) => healthOf(n).includes(f as never)).length
    const middle = k === middleKey
    const common = { key: k, color: 0, x: 0, y: 0, count, stale: flag('stale'), pending: flag('pending'), broken: flag('broken'), never: flag('never'), middle }
    if (whole) {
      const name = k.slice('repo:'.length)
      return {
        ...common, kind: 'repo', cluster: 'note', label: name, repo: name, color: name === SHARED_REPO ? 5 : i % 5, r: middle ? HUB_R : radiusOf(count),
        ...(count > BIG_REPO ? { clusters: new Set(body.map(clusterOf)).size } : {}),
      }
    }
    if (k === 'hub') {
      const total = notes.filter((n) => !n.is_hub).length
      return { ...common, kind: 'hub', cluster: 'hub', label: '_hub', sub: opts.repo, r: HUB_R, count: total, stale: 0, pending: 0, broken: 0, never: 0 }
    }
    return { ...common, kind: 'cluster', cluster: k as Cluster, label: '', r: radiusOf(count) }
  }
  const all = [...(middleKey ? [middleKey] : []), ...around].map((k) => circle(k, around.indexOf(k)))
  const mid = all.find((c) => c.middle)
  const rest = all.filter((c) => !c.middle)
  const dims = rest.map((c) => ({ w: c.r * 2 + 16, h: c.r * 2 + 44 }))
  const centres = rest.length === 1 && !mid ? [{ x: 0, y: 0 }] : placeOnRing(dims, GAP, mid ? { w: mid.r * 2, h: mid.r * 2 } : undefined)
  rest.forEach((c, i) => { c.x = centres[i].x; c.y = centres[i].y })

  const counts = new Map<string, number>()
  for (const l of links) {
    const a = keyOf.get(l.src)
    const b = keyOf.get(l.dst)
    if (l.broken || !a || !b || a === b) continue
    const id = a < b ? `${a}|${b}` : `${b}|${a}`
    counts.set(id, (counts.get(id) ?? 0) + 1)
  }
  const edges = [...counts].sort(([x], [y]) => byKey(x, y)).map(([id, count]) => { const [a, b] = id.split('|'); return { id, a, b, count } })
  return { circles: all, edges }
}
