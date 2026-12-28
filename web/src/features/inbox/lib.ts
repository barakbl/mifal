import type { AttentionItem, AttentionKind } from '@/lib/api/types'

/** Every kind, in the order the inbox shows them: what blocks a run first, brain, production and setup last. */
export const KINDS: AttentionKind[] = ['question', 'environment', 'merge_failed', 'base_red', 'run_failed', 'needs_review', 'brain', 'prod', 'setup', 'usage_limit', 'manager', 'brain_recurring', 'stub', 'web_access', 'umbrella_stuck', 'umbrella_turn', 'design_check', 'author_ok', 'challenge', 'challenger_action', 'tip_compare', 'more_time', 'lab', 'net_result', 'agents_killed']

export const KIND_LABEL: Record<AttentionKind, string> = {
  question: 'Question',
  environment: 'Environment problem',
  merge_failed: 'Merge failed',
  run_failed: 'Run failed',
  needs_review: 'Needs review',
  brain: 'Knowledge',
  prod: 'Production',
  setup: 'Setup',
  base_red: 'Main is red',
  usage_limit: 'Claude usage limit',
  manager: 'Manager suggests',
  brain_recurring: 'Fix the source',
  stub: 'Orphaned stub',
  web_access: 'Web access',
  more_time: 'More time',
  umbrella_stuck: 'Umbrella stuck',
  umbrella_turn: 'Umbrella ready for you',
  design_check: 'Design check missing',
  author_ok: 'Waiting for your OK',
  challenge: 'Challenge',
  challenger_action: 'Challenger did',
  tip_compare: 'Effort comparison',
  lab: 'Lab',
  net_result: 'Safety net',
  agents_killed: 'Agents stopped from outside',
}

/** Questions and environment problems are one group (both block a run), so they interleave by wait. */
const GROUP: Record<AttentionKind, number> = { question: 0, environment: 0, merge_failed: 1, run_failed: 2, needs_review: 3, brain: 4, prod: 5, setup: 6, base_red: 1, usage_limit: 7, manager: 2, brain_recurring: 2, stub: 2, web_access: 0, umbrella_stuck: 2, umbrella_turn: 2, design_check: 2, author_ok: 0, challenge: 2, challenger_action: 2, tip_compare: 8, more_time: 0, lab: 2, net_result: 2, agents_killed: 2 }

function since(i: AttentionItem): number {
  const t = i.since ? Date.parse(i.since) : NaN
  return Number.isNaN(t) ? Infinity : t
}

/** Blocking things first; inside a group the longest wait first (no `since` last), then by id. Does not mutate. */
export function sortAttention(items: AttentionItem[]): AttentionItem[] {
  return [...items].sort((a, b) => {
    const g = GROUP[a.kind] - GROUP[b.kind]
    if (g) return g
    const sa = since(a)
    const sb = since(b)
    if (sa !== sb) return sa < sb ? -1 : 1
    return a.id < b.id ? -1 : a.id > b.id ? 1 : 0
  })
}

/** "waiting 3 h"; null when the item has no start time. */
export function waitingLabel(sinceIso: string | null, now: number): string | null {
  const t = sinceIso ? Date.parse(sinceIso) : NaN
  if (Number.isNaN(t)) return null
  const min = Math.max(0, Math.floor((now - t) / 60000))
  if (min < 1) return 'waiting less than a minute'
  if (min < 60) return `waiting ${min} min`
  const h = Math.floor(min / 60)
  if (h < 48) return `waiting ${h} h`
  return `waiting ${Math.floor(h / 24)} d`
}

export interface InboxFilters { repos: string[]; kinds: AttentionKind[] }

/** Filters live in the URL as `?repo=<id>&repo=…&kind=…`; unknown kinds are ignored. */
export function parseFilters(p: URLSearchParams): InboxFilters {
  return {
    repos: [...new Set(p.getAll('repo').filter(Boolean))],
    kinds: [...new Set(p.getAll('kind').filter((k): k is AttentionKind => (KINDS as string[]).includes(k)))],
  }
}

export function serializeFilters(f: InboxFilters): URLSearchParams {
  const p = new URLSearchParams()
  for (const r of f.repos) p.append('repo', r)
  for (const k of f.kinds) p.append('kind', k)
  return p
}

export function applyFilters(items: AttentionItem[], f: InboxFilters): AttentionItem[] {
  return items.filter((i) => (!f.repos.length || f.repos.includes(i.repo)) && (!f.kinds.length || f.kinds.includes(i.kind)))
}
