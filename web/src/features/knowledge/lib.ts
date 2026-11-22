// Pure helpers for the Knowledge page (docs/repo-knowledge.md §9, §10).
import type {
  CommandStatus, KnowledgeDestination, KnowledgeItem, KnowledgeSource, KnowledgeView, MemoryType, ProfileStatus,
  RepoProfile, RepoProfileView, UpdateKnowledgeRequest, VerifiedCommand,
} from '@/lib/api/types'
import { CHECK_KINDS } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'

export type InboxTab = 'pending' | 'claude_md' | 'history'

export const MEMORY_TYPES: { value: MemoryType; label: string; help: string }[] = [
  { value: 'project', label: 'Project', help: 'How this project works' },
  { value: 'reference', label: 'Reference', help: 'Where to find things' },
  { value: 'feedback', label: 'Feedback', help: 'How you want agents to behave' },
]

export const DESTINATIONS: { value: KnowledgeDestination; label: string; hint: string }[] = [
  { value: 'claude_md', label: 'CLAUDE.md', hint: 'public' },
  { value: 'memory', label: 'Memory', hint: 'private' },
]

export const DEFAULT_SECTION = 'Notes'

/**
 * Which tab an item belongs to.
 * - Pending: waiting for a decision, plus memory items whose write failed (approving again retries).
 * - For CLAUDE.md: approved CLAUDE.md items, waiting for the next PR.
 * - History: applied and rejected.
 */
export function tabOf(item: KnowledgeItem): InboxTab {
  switch (item.status) {
    case 'pending': return 'pending'
    case 'failed': return 'pending'
    case 'approved': return item.destination === 'claude_md' ? 'claude_md' : 'pending'
    default: return 'history'
  }
}

export function groupItems(items: KnowledgeItem[]): Record<InboxTab, KnowledgeItem[]> {
  const out: Record<InboxTab, KnowledgeItem[]> = { pending: [], claude_md: [], history: [] }
  for (const i of items) out[tabOf(i)].push(i)
  return out
}

/** Items that can still be approved (a failed memory write is approved again to retry). */
export const isDecidable = (i: KnowledgeItem) => i.status === 'pending' || i.status === 'failed'
/** Items that can still be rejected: also an approved CLAUDE.md note that waits for the next pull request. */
export const isRejectable = (i: KnowledgeItem) => isDecidable(i) || i.status === 'approved'
/** Items whose text and destination can still change (the server allows pending and approved). */
export const isEditable = (i: KnowledgeItem) => i.status === 'pending' || i.status === 'approved'

/** The patch an optimistic update applies to the cached item (the server is the source of truth afterwards). */
export function applyPatch(item: KnowledgeItem, patch: UpdateKnowledgeRequest): KnowledgeItem {
  return { ...item, ...patch, section: patch.section !== undefined ? patch.section : item.section }
}

export function recount(items: KnowledgeItem[], prev: KnowledgeView['counts']): KnowledgeView['counts'] {
  return {
    pending: items.filter((i) => i.status === 'pending' || i.status === 'failed').length,
    approved: items.filter((i) => i.status === 'approved').length,
    applied: Math.max(prev.applied, items.filter((i) => i.status === 'applied').length),
  }
}

/** Path of the run a learning came from. */
export function sourcePath(repo: string, s: KnowledgeSource): string {
  const step = s.step ? `#step-${encodeURIComponent(s.step)}` : ''
  return repoPath(repo, `/runs/${encodeURIComponent(s.ticket)}/${s.seq}${step}`)
}

export function sourceLabel(s: KnowledgeSource): string {
  const run = s.ticket === 'explore' ? `Explore run ${s.seq}` : `#${s.ticket} · run ${s.seq}`
  return s.node_name ? `${run} · ${s.node_name}` : run
}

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

/** True when a keydown target is somewhere the user types (so single-letter shortcuts stay out of the way). */
export function isTypingTarget(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null
  if (!el?.tagName) return false
  return el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) || el.getAttribute?.('role') === 'combobox'
}
