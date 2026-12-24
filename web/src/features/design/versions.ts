// Versions of a demo option: ordering, labels and the default pair for side-by-side compare.
import type { DesignVersion } from '@/lib/api/types'

/** What one Apply job may cost at most (server design_build.APPLY_LIMITS), shown next to the button. */
export const APPLY_CAP_USD = 2

/** What one review may cost at most (two reviewers at $1.5, server design_review REVIEW_LIMITS), shown next to Run review. */
export const REVIEW_CAP_USD = 3

/** What one option's build may cost at most (server design_build.BUILD_LIMITS), also the cap of a single option. */
export const BUILD_CAP_USD = 5

const num = (v: string) => Number(v.slice(1))

export function sortVersions(ids: string[]): string[] {
  return [...ids].sort((a, b) => num(a) - num(b))
}

export function latestVersion(ids: string[]): string | null {
  const s = sortVersions(ids)
  return s.length ? s[s.length - 1] : null
}

/** The version the next Apply makes: `v2` → `v3`. */
export function nextVersion(id: string): string {
  return `v${num(id) + 1}`
}

/** The two versions compare starts with: the one before the latest, and the latest. Null with fewer than two. */
export function compareDefault(ids: string[]): [string, string] | null {
  const s = sortVersions(ids)
  return s.length < 2 ? null : [s[s.length - 2], s[s.length - 1]]
}

/** "v2 · changes applied" / "v3 · restored from v1" / "v1 · built" */
export function versionLabel(v: Pick<DesignVersion, 'id' | 'kind' | 'from_version'>): string {
  const what = v.kind === 'restore' ? `restored from ${v.from_version ?? '?'}` : v.kind === 'apply' ? 'changes applied' : 'built'
  return `${v.id} · ${what}`
}

/** The look of a version select (the canvas and the compare view share it): focus ring and a tall touch target on a phone. */
export const VERSION_SELECT_CLASS =
  'h-8 max-w-full rounded-lg border bg-background px-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11'
