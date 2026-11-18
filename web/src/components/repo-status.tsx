import type { RepoSummary } from '@/lib/api/types'
import { cn } from '@/lib/utils'

export type RepoStatusKind = 'running' | 'idle' | 'paused' | 'setup' | 'missing'

export interface RepoStatus {
  kind: RepoStatusKind
  label: string
  dot: string
}

/** One status for a repo, shared by the switcher dot and anything else that summarises a repo. */
export function repoStatus(repo: RepoSummary): RepoStatus {
  if (repo.state !== 'ok') {
    return { kind: 'missing', label: repo.state === 'not_git' ? 'Not a git repo' : 'Folder missing', dot: 'bg-muted-foreground/40' }
  }
  const rt = repo.runtime
  if (rt && rt.needs_setup.length > 0) return { kind: 'setup', label: 'Setup needed', dot: 'bg-status-fail' }
  if (rt?.state === 'paused') return { kind: 'paused', label: 'Paused', dot: 'bg-status-warn' }
  if (repo.counts.running > 0 || (rt?.running ?? 0) > 0) {
    const n = Math.max(repo.counts.running, rt?.running ?? 0)
    return { kind: 'running', label: `${n} running`, dot: 'bg-status-ok' }
  }
  if (!rt || rt.state === 'stopped') return { kind: 'idle', label: 'Idle', dot: 'bg-status-idle' }
  return { kind: 'idle', label: 'Idle', dot: 'bg-status-ok/60' }
}

/** Small status dot; animated while runs are active. Decorative: pair it with a text label. */
export function RepoStatusDot({ repo, className }: { repo: RepoSummary; className?: string }) {
  const s = repoStatus(repo)
  return (
    <span aria-hidden data-status={s.kind} className={cn('relative inline-flex size-2 shrink-0', className)}>
      <span className={cn('size-2 rounded-full', s.dot)} />
      {s.kind === 'running' && <span className={cn('absolute inset-0 rounded-full opacity-60 motion-safe:animate-ping', s.dot)} />}
    </span>
  )
}
