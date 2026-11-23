// Pure helpers for the profile card (docs/repo-knowledge.md §9, §10).
import type { CommandStatus, ProfileStatus, RepoProfile, RepoProfileView, VerifiedCommand } from '@/lib/api/types'
import { CHECK_KINDS } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'

/** Path of an explore run. */
export function explorePath(repo: string, view: RepoProfileView): string | null {
  const ref = view.explore_run
  return ref ? repoPath(repo, `/runs/${encodeURIComponent(ref.ticket || 'explore')}/${ref.seq}`) : null
}

export type ProfileBadge = { kind: ProfileStatus | 'checking' | 'none'; label: string }

export function profileBadge(view: RepoProfileView): ProfileBadge {
  if (view.verifying) return { kind: 'checking', label: 'Checking…' }
  const p = view.profile
  if (!p) return { kind: 'none', label: 'Not verified' }
  const labels: Record<ProfileStatus, string> = { verified: 'Verified', partial: 'Partial', failed: 'Failed', unverified: 'Not verified' }
  return { kind: p.status, label: labels[p.status] }
}

export interface CommandRow { key: 'install' | (typeof CHECK_KINDS)[number]; label: string; command: VerifiedCommand | null }

/** install + test/lint/typecheck/build rows; a kind the explorer found nothing for has `command: null`. */
export function commandRows(p: RepoProfile): CommandRow[] {
  return [
    { key: 'install', label: 'Install', command: p.install },
    ...CHECK_KINDS.map((k) => ({ key: k, label: k[0].toUpperCase() + k.slice(1), command: p.commands[k] ?? null })),
  ]
}

export const STATUS_LABEL: Record<CommandStatus, string> = {
  pass: 'Passed', fail: 'Failed', error: 'Error', skipped: 'Skipped', unverified: 'Not run',
}

/** Base-sha short form. */
export const sha7 = (sha: string | null | undefined) => (sha ? sha.slice(0, 7) : null)
