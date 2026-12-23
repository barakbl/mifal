// The Challenger's view of a run (#1200): reads the stored scorecard (#1207) for display. No model call, no rules of
// its own: the numbers are the scorecard's. A field that is "unknown" stays unknown.
import type { Scorecard, SeenBefore } from '@/lib/api/types'

export type Verdict = 'clean' | 'rework' | 'failed'
/** A number from the scorecard: a count, or `null` for "unknown" / missing. */
export type Count = number | null

export const num = (v: unknown): Count => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const rec = (v: unknown): Record<string, unknown> | null => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null)
const counts = (v: unknown): Record<string, number> | null => {
  const o = rec(v)
  if (!o) return null
  return Object.fromEntries(Object.entries(o).filter(([, n]) => typeof n === 'number')) as Record<string, number>
}
const sum = (o: Record<string, number> | null): Count => (o ? Object.values(o).reduce((a, b) => a + b, 0) : null)

/** Where the rework started, in words (docs/challenger.md "Where the rework started"). */
export const ORIGIN_LABEL: Record<string, string> = {
  ticket: 'the ticket', limit: 'a limit', environment: 'the environment', review_false_alarm: 'a review false alarm', plan: 'the plan', code: 'the code',
}
export const SETTLED_LABEL: Record<string, string> = { owner: 'you', coder_decides: 'the Coder', skipped: 'skipped', manager: 'the Manager' }

export function verdict(card: Scorecard): Verdict {
  const status = rec(card.result)?.status
  if (status === 'failed') return 'failed'
  return card.clean_pass === true ? 'clean' : 'rework'
}

export interface ViewRows {
  verdict: Verdict
  failed: { cls: string | null; cause: string | null; seen: SeenBefore | null } | null
  planRounds: Count
  questions: { asked: Count; by: [string, number][] }
  codeRounds: Count
  failedChecks: { total: Count; by: [string, number][] }
  reviewRounds: Count
  serious: { total: number; outcomes: [string, number][] } | null
  help: { total: Count; parts: [string, Count][] }
  byRole: [string, number][]
  costUsd: Count
  reworkShare: Count
  originLabel: string | null
}

export function rows(card: Scorecard, seen?: SeenBefore | null): ViewRows {
  const v = verdict(card)
  const result = rec(card.result)
  const plan = rec(card.plan)
  const code = rec(card.code)
  const review = rec(card.review)
  const help = rec(card.help)
  const money = rec(card.money)
  const rework = rec(card.rework)
  const origin = typeof card.rework_origin === 'string' && card.rework_origin !== 'unknown' ? card.rework_origin : null
  const by = counts(plan?.questions_settled_by)
  const checks = counts(code?.failed_checks)
  const sf = rec(review?.serious_findings)
  let serious: ViewRows['serious'] = null
  if (sf) {
    const outcomes: Record<string, number> = {}
    let total = 0
    for (const slot of Object.values(sf)) {
      for (const [k, n] of Object.entries(counts(slot) ?? {})) {
        if (k === 'total') total += n
        else outcomes[k] = (outcomes[k] ?? 0) + n
      }
    }
    serious = { total, outcomes: Object.entries(outcomes).filter(([, n]) => n > 0) }
  }
  const helpParts: [string, Count][] = [['Manager', num(help?.manager_actions)], ['Inspector notes', num(help?.inspector_notes)], ['Owner rerun', num(help?.owner_reruns)]]
  const known = helpParts.filter(([, n]) => n !== null) as [string, number][]
  return {
    verdict: v,
    failed: v === 'failed'
      ? { cls: typeof result?.error_reason === 'string' ? result.error_reason.split(':')[0].trim() || null : null, cause: typeof result?.error_reason === 'string' ? result.error_reason : null, seen: seen ?? null }
      : null,
    planRounds: num(plan?.planner_steps),
    questions: { asked: num(plan?.questions_asked), by: Object.entries(by ?? {}).filter(([, n]) => n > 0) },
    codeRounds: num(code?.coder_steps),
    failedChecks: { total: sum(checks), by: Object.entries(checks ?? {}) },
    reviewRounds: num(review?.rounds),
    serious,
    help: { total: known.length ? known.reduce((a, [, n]) => a + n, 0) : null, parts: helpParts },
    byRole: Object.entries(counts(money?.by_role) ?? {}),
    costUsd: num(money?.cost_usd),
    reworkShare: num(rework?.share),
    originLabel: origin ? (ORIGIN_LABEL[origin] ?? origin) : null,
  }
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
