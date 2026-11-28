import type { FollowUp, FollowUpImpact } from '@/lib/api/types'

export type View = 'grouped' | 'ranked'

/** The selected options of each filter; an empty list means "any". */
export interface Filters { impact: string[]; reviewer: string[]; category: string[] }
export const NO_FILTERS: Filters = { impact: [], reviewer: [], category: [] }
export const IMPACTS: FollowUpImpact[] = ['high', 'medium', 'low']
export const UNRANKED = 'unranked'
export const NO_CATEGORY = 'uncategorised'

const IMPACT_RANK: Record<string, number> = { high: 0, medium: 1, low: 2 }
const EFFORT_RANK: Record<string, number> = { S: 0, M: 1, L: 2 }

/** Impact high to low, then effort S to L, then newest first; unranked last (the server's `sort=rank`). */
export function compareRank(a: FollowUp, b: FollowUp): number {
  const d = (IMPACT_RANK[a.impact ?? ''] ?? 3) - (IMPACT_RANK[b.impact ?? ''] ?? 3)
    || (EFFORT_RANK[a.effort ?? ''] ?? 3) - (EFFORT_RANK[b.effort ?? ''] ?? 3)
  if (d) return d
  return b.created_at.localeCompare(a.created_at) || b.id - a.id
}

export const impactOf = (it: FollowUp): string => it.impact ?? UNRANKED
export const categoryOf = (it: FollowUp): string => it.category ?? NO_CATEGORY

const hasAny = (sel: string[], v: string) => sel.length === 0 || sel.includes(v)

export function matches(it: FollowUp, f: Filters, skip?: keyof Filters): boolean {
  return (skip === 'impact' || hasAny(f.impact, impactOf(it)))
    && (skip === 'reviewer' || hasAny(f.reviewer, it.reviewer || '—'))
    && (skip === 'category' || hasAny(f.category, categoryOf(it)))
}

export const filterItems = (items: FollowUp[], f: Filters): FollowUp[] => items.filter((it) => matches(it, f))
export const activeFilterCount = (f: Filters) => f.impact.length + f.reviewer.length + f.category.length

export interface Option { value: string; count: number }

/** The options of one filter with their counts among the items that pass the *other* filters. */
export function optionsFor(items: FollowUp[], f: Filters, key: keyof Filters): Option[] {
  const pick = key === 'impact' ? impactOf : key === 'reviewer' ? (it: FollowUp) => it.reviewer || '—' : categoryOf
  const counts = new Map<string, number>()
  for (const it of items) if (matches(it, f, key)) counts.set(pick(it), (counts.get(pick(it)) ?? 0) + 1)
  for (const v of f[key]) if (!counts.has(v)) counts.set(v, 0)  // a selected option stays visible at 0
  const order = (v: string) => (key === 'impact' ? (IMPACT_RANK[v] ?? 3) : 0)
  return [...counts].map(([value, count]) => ({ value, count }))
    .sort((a, b) => order(a.value) - order(b.value) || b.count - a.count || a.value.localeCompare(b.value))
}

export interface RunGroup { seq: number; items: FollowUp[] }
export interface TicketGroupData {
  ticket: string
  title: string | null
  prUrl: string | null
  count: number
  best: FollowUp
  /** Every item of the group in display order: runs newest first, items by rank inside a run. */
  runs: RunGroup[]
  ids: number[]
}

/** One group per source ticket; groups ordered by their best item, runs newest first, items by rank. */
export function groupByTicket(items: FollowUp[]): TicketGroupData[] {
  const by = new Map<string, FollowUp[]>()
  for (const it of items) by.set(it.run_ticket, [...(by.get(it.run_ticket) ?? []), it])
  const groups: TicketGroupData[] = []
  for (const [ticket, list] of by) {
    const sorted = [...list].sort(compareRank)
    const runs = new Map<number, FollowUp[]>()
    for (const it of sorted) runs.set(it.run_seq, [...(runs.get(it.run_seq) ?? []), it])
    groups.push({
      ticket,
      title: sorted.find((i) => i.ticket_title)?.ticket_title ?? null,
      prUrl: sorted.find((i) => i.pr_url)?.pr_url ?? null,
      count: sorted.length,
      best: sorted[0],
      runs: [...runs].map(([seq, its]) => ({ seq, items: its })).sort((a, b) => b.seq - a.seq),
      ids: sorted.map((i) => i.id),
    })
  }
  return groups.sort((a, b) => compareRank(a.best, b.best) || a.ticket.localeCompare(b.ticket, undefined, { numeric: true }))
}

/** The first `limit` items of a group in display order, as ids. */
export function firstIds(g: TicketGroupData, limit: number): Set<number> {
  const out = new Set<number>()
  for (const r of g.runs) for (const it of r.items) if (out.size < limit) out.add(it.id)
  return out
}

/* ---- the URL and the remembered view ---- */

export const VIEW_KEY = 'mifal:follow-ups:view'

export function filtersFromParams(p: URLSearchParams): Filters {
  const known = (v: string) => v === UNRANKED || IMPACTS.includes(v as FollowUpImpact)
  return { impact: p.getAll('impact').filter(known), reviewer: p.getAll('reviewer'), category: p.getAll('category') }
}

export function filtersToParams(f: Filters, view: View | null, base: URLSearchParams = new URLSearchParams()): URLSearchParams {
  const p = new URLSearchParams(base)
  for (const k of ['impact', 'reviewer', 'category', 'view']) p.delete(k)
  for (const k of ['impact', 'reviewer', 'category'] as const) for (const v of f[k]) p.append(k, v)
  if (view) p.set('view', view)
  return p
}

export function storedView(): View {
  try { return localStorage.getItem(VIEW_KEY) === 'ranked' ? 'ranked' : 'grouped' } catch { return 'grouped' }
}
export function rememberView(v: View) {
  try { localStorage.setItem(VIEW_KEY, v) } catch { /* private mode: the choice is kept for this visit only */ }
}
