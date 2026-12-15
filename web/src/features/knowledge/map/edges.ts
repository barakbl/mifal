import type { BrainMap } from '@/lib/api/types'

export type EdgeKind = 'link' | 'source' | 'paths' | 'together'
export const DERIVED_KINDS = ['source', 'paths', 'together'] as const
export type DerivedKind = (typeof DERIVED_KINDS)[number]
export const EDGE_LABEL: Record<EdgeKind, string> = { link: 'Links', source: 'Same run', paths: 'Same code paths', together: 'Used together' }
export const EDGE_HINT: Record<EdgeKind, string> = {
  link: 'A note links to another one', source: 'Written from the same run', paths: 'Cite the same code files', together: 'Opened in the same step',
}

export interface DerivedEdge { id: string; kind: DerivedKind; a: string; b: string; weight: number }

const MAX_GROUP = 12 // a key shared by more notes than this says little: it would draw a hairball
const STROKE_MIN = 1.5
const STROKE_MAX = 6

/** The stroke of a used-together line: thicker with more steps, 1.5 to 6 px. */
export function togetherStroke(weight: number, max: number): number {
  if (max <= 1) return 2.5
  return STROKE_MIN + ((STROKE_MAX - STROKE_MIN) * (Math.min(weight, max) - 1)) / (max - 1)
}

/** Notes that share a key (a source run, a code path) are chained in order, so a group of n notes makes n-1 lines. */
function shared(keys: Map<string, string[]>, kind: DerivedKind, out: DerivedEdge[], seen: Set<string>) {
  for (const ids of keys.values()) {
    const group = [...new Set(ids)].sort()
    if (group.length < 2 || group.length > MAX_GROUP) continue
    for (let i = 1; i < group.length; i++) {
      const id = `${kind}:${group[i - 1]}|${group[i]}`
      if (seen.has(id)) continue
      seen.add(id)
      out.push({ id, kind, a: group[i - 1], b: group[i], weight: 1 })
    }
  }
}

/** The edges of the kinds that are switched on (links are drawn by the graph itself). */
export function derivedEdges(map: BrainMap, kinds: ReadonlySet<EdgeKind>): DerivedEdge[] {
  const ids = new Set(map.notes.map((n) => n.id))
  const out: DerivedEdge[] = []
  const seen = new Set<string>()
  for (const kind of ['source', 'paths'] as const) {
    if (!kinds.has(kind)) continue
    const keys = new Map<string, string[]>()
    for (const n of map.notes) for (const k of (kind === 'source' ? n.sources : n.paths) ?? []) keys.set(k, [...(keys.get(k) ?? []), n.id])
    shared(keys, kind, out, seen)
  }
  if (kinds.has('together')) {
    for (const t of map.together ?? []) {
      if (t.a === t.b || !ids.has(t.a) || !ids.has(t.b)) continue
      const [a, b] = t.a < t.b ? [t.a, t.b] : [t.b, t.a]
      const id = `together:${a}|${b}`
      if (seen.has(id)) continue
      seen.add(id)
      out.push({ id, kind: 'together', a, b, weight: t.weight })
    }
  }
  return out
}
