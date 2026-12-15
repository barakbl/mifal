import type { BrainMap } from '@/lib/api/types'
import { derivedEdges, type EdgeKind } from './edges'

export const ALL_KINDS: ReadonlySet<EdgeKind> = new Set<EdgeKind>(['link', 'source', 'paths', 'together'])
export type Hops = 1 | 2
export interface Focus { id: string; hops: Hops }

/** The notes in reach of the focused one, how many hops away each is, and who touches whom. */
export interface Reach { ids: Set<string>; dist: Map<string, number>; adjacent: Map<string, Set<string>> }

/** The notes within `hops` of a note, counting every kind of edge (links as written, same run, same code paths, used
 *  together) in both directions; a broken link goes nowhere and counts for nothing. */
export function neighbourhood(map: BrainMap, id: string, hops: Hops): Reach {
  const known = new Set(map.notes.map((n) => n.id))
  const adjacent = new Map<string, Set<string>>()
  const join = (a: string, b: string) => {
    if (a === b || !known.has(a) || !known.has(b)) return
    adjacent.set(a, (adjacent.get(a) ?? new Set()).add(b))
    adjacent.set(b, (adjacent.get(b) ?? new Set()).add(a))
  }
  for (const l of map.links) if (!l.broken) join(l.src, l.dst)
  for (const d of derivedEdges(map, ALL_KINDS)) join(d.a, d.b)
  const dist = new Map<string, number>()
  if (!known.has(id)) return { ids: new Set(), dist, adjacent }
  dist.set(id, 0)
  let frontier = [id]
  for (let h = 1; h <= hops; h++) {
    const next: string[] = []
    for (const a of frontier) for (const b of adjacent.get(a) ?? []) if (!dist.has(b)) { dist.set(b, h); next.push(b) }
    frontier = next
  }
  return { ids: new Set(dist.keys()), dist, adjacent }
}

/** True when a line between `a` and `b` is drawn in focus: both ends are in reach and one of them is closer than the last hop. */
export function inFocus(reach: Reach, hops: Hops, a: string, b: string): boolean {
  const da = reach.dist.get(a)
  const db = reach.dist.get(b)
  return da !== undefined && db !== undefined && Math.min(da, db) < hops
}
