// Pure helpers for the profile card (docs/repo-knowledge.md §9, §10).
import type { BrainNote, BrainRefusal, BrainRefusalCode, CommandStatus, ProfileStatus, RepoProfile, RepoProfileView, VerifiedCommand } from '@/lib/api/types'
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

export type NoteSortKey = 'title' | 'shown' | 'delivered' | 'last_used'
export type NoteSortDir = 'asc' | 'desc'

export const NOTE_SORT_LABEL: Record<NoteSortKey, string> = { title: 'Title', shown: 'Shown', delivered: 'Delivered', last_used: 'Last used' }

/** The kinds of a note (docs/brain.md), with the label the page shows. */
export const NOTE_KIND_LABEL: Record<string, string> = {
  decision: 'Decision', convention: 'Convention', architecture: 'Architecture',
  environment: 'Environment', 'flaky-test': 'Flaky test', 'test-howto': 'Test how-to',
}
export const NOTE_KINDS = Object.keys(NOTE_KIND_LABEL)

/** The kind filter's "no kind yet" choice: notes the one-time kind pass has not classified. */
export const NOT_CLASSIFIED = '__none'

export const kindLabel = (kind: string | undefined) => (kind ? (NOTE_KIND_LABEL[kind] ?? kind) : '')

/** The note list's filter: the text (title, summary, type, kind), a kind ('' = all, NOT_CLASSIFIED = no kind) and, optionally, only notes no agent has ever opened. */
export function filterNotes(notes: BrainNote[], text: string, neverOpened: boolean, kind = ''): BrainNote[] {
  const f = text.trim().toLowerCase()
  return notes.filter(
    (n) => (!f || `${n.title} ${n.summary} ${n.type} ${n.kind ?? ''}`.toLowerCase().includes(f))
      && (!neverOpened || n.opened === 0) && (!kind || (kind === NOT_CLASSIFIED ? !n.kind : n.kind === kind)),
  )
}

/** A sorted copy. Notes never used sort as the oldest; ties keep the title order. */
export function sortNotes(notes: BrainNote[], key: NoteSortKey, dir: NoteSortDir): BrainNote[] {
  const sign = dir === 'asc' ? 1 : -1
  const value = (n: BrainNote): number => (key === 'shown' ? n.shown : key === 'delivered' ? n.delivered : n.last_used ? Date.parse(n.last_used) || 0 : 0)
  return [...notes].sort((a, b) => {
    const byTitle = a.title.localeCompare(b.title)
    if (key === 'title') return sign * byTitle
    return sign * (value(a) - value(b)) || byTitle
  })
}

/** The re-check line of a note (docs/brain.md §13): "Confirmed on <day>", else "Re-check pending", else nothing. A note
 * that was confirmed and has been queued again shows the pending state: the confirmation is out of date. */
export function recheckLabel(n: Pick<BrainNote, 'last_confirmed' | 'recheck_pending'>): string | null {
  if (n.recheck_pending) return 'Re-check pending'
  return n.last_confirmed ? `Confirmed on ${n.last_confirmed.slice(0, 10)}` : null
}

export const REFUSAL_LABEL: Record<BrainRefusalCode, string> = {
  wrong: 'Wrong',
  trivial: 'Trivial',
  duplicate: 'Duplicate',
  out_of_date: 'Out of date',
  other: 'Other',
}

export const REFUSAL_CODES = Object.keys(REFUSAL_LABEL) as BrainRefusalCode[]

/** A reason is ready when a code is picked, and "Other" has a line of text. */
export const refusalReady = (r: BrainRefusal | undefined): r is BrainRefusal => !!r && (r.code !== 'other' || r.text.trim() !== '')
