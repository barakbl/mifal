import type { PathInspection, RepoSummary } from '@/lib/api/types'

/** "/Users/me/dev/app" → "~/dev/app" (best effort; the server may already send "~"). */
export function tildify(path: string): string {
  return path.replace(/^\/(?:Users|home)\/[^/]+(?=\/|$)/, '~')
}

/** True when the inspection allows adding/relocating. `selfId`: a conflict with that repo is fine (relocating). */
export function isAddable(i: PathInspection | undefined, selfId?: string): boolean {
  if (!i) return false
  const selfConflict = !!selfId && i.conflict?.repo_id === selfId
  if (i.conflict && !selfConflict) return false
  if (i.error && !selfConflict) return false
  return i.exists && i.is_dir && i.is_git
}

export function runLabel(run: RepoSummary['live'][number]): string {
  return run.ticket === 'explore' ? 'Explore' : `#${run.ticket}`
}
