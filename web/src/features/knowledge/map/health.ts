import type { BrainMap, BrainMapNote, HealthKey } from '@/lib/api/types'

export type { HealthKey }

export interface HealthInfo { key: HealthKey; label: string; long: string; hint: string }

/** The health flags the server computes per note (brain_map._health), in the order the strip shows them. */
export const HEALTH: readonly HealthInfo[] = [
  { key: 'stale', label: 'stale', long: 'Stale or queued for re-check', hint: 'verified more than 90 days ago, or waiting for a re-check' },
  { key: 'pending', label: 'pending', long: 'Pending in the diff', hint: 'changed in the pending diff, waiting for approval' },
  { key: 'broken', label: 'broken', long: 'Broken link', hint: 'links to a note that does not exist' },
  { key: 'never', label: 'never opened', long: 'Never opened', hint: 'shown to agents but never opened or cited' },
  { key: 'new', label: 'new', long: 'New (last 7 days)', hint: 'added or changed in the last 7 days' },
]
export const HEALTH_BY_KEY = Object.fromEntries(HEALTH.map((h) => [h.key, h])) as Record<HealthKey, HealthInfo>
/** The flags that mean a note needs attention; `new` is information. */
export const ISSUE_KEYS: readonly HealthKey[] = ['stale', 'pending', 'broken', 'never']

/** A note's flags (an older server sends none). */
export const healthOf = (n: Pick<BrainMapNote, 'health'>): HealthKey[] => n.health ?? []

/** The notes of the map without the hub: the hub is never flagged and not counted. */
export const realNotes = (notes: BrainMapNote[]) => notes.filter((n) => !n.is_hub)

export function healthCounts(notes: BrainMapNote[]): Record<HealthKey, number> {
  const c: Record<HealthKey, number> = { stale: 0, pending: 0, broken: 0, never: 0, new: 0 }
  for (const n of realNotes(notes)) for (const k of healthOf(n)) if (k in c) c[k]++
  return c
}

/** A note passes when no filter is on, or it has any of the chosen flags. The hub always passes. */
export function matchesHealth(n: BrainMapNote, filters: ReadonlySet<HealthKey>): boolean {
  if (filters.size === 0 || n.is_hub) return true
  return healthOf(n).some((k) => filters.has(k))
}

export type Health = Record<HealthKey, boolean>

/** Every note's flags as booleans, by id (the server computes the flags). */
export function healthMap(map: BrainMap): Map<string, Health> {
  return new Map(map.notes.map((n) => {
    const keys = healthOf(n)
    return [n.id, { stale: keys.includes('stale'), pending: keys.includes('pending'), broken: keys.includes('broken'), never: keys.includes('never'), new: keys.includes('new') }]
  }))
}

export interface Filters { types: ReadonlySet<string>; health: ReadonlySet<HealthKey>; repos: ReadonlySet<string> }
export const NO_FILTERS: Filters = { types: new Set(), health: new Set(), repos: new Set() }
export const filtersOn = (f: Filters) => f.types.size + f.health.size + f.repos.size > 0

/** Within a group the choices are "any of"; between groups they are "and". */
export function passes(n: BrainMapNote, h: Health | undefined, f: Filters): boolean {
  if (f.types.size && !f.types.has(n.cluster)) return false
  if (f.health.size && !(h && [...f.health].some((k) => h[k]))) return false
  if (f.repos.size && !n.repos.some((r) => f.repos.has(r))) return false
  return true
}
