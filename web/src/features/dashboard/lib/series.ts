// Pure helpers behind the three panels below the timeline: bar scaling, shares and day ranges.
import type { DashBreakdownRow, DashDay, DashFailureReason } from '@/lib/api/types'

export type DayMetric = 'runs' | 'cost'
export type SpendMetric = 'cost' | 'duration'

export const dayRuns = (d: DashDay) => d.succeeded + d.failed + d.cancelled + d.other
export const dayValue = (d: DashDay, m: DayMetric) => (m === 'cost' ? d.cost_usd : dayRuns(d))

/** Round `max` up to 1, 2, 2.5, 5 or 10 times a power of ten, so the top gridline is a round number. Zero-safe. */
export function niceMax(max: number): number {
  if (!Number.isFinite(max) || max <= 0) return 1
  const exp = Math.floor(Math.log10(max))
  const base = 10 ** exp
  const f = max / base
  const step = [1, 2, 2.5, 5, 10].find((s) => f <= s + 1e-9) ?? 10
  return step * base
}

/** Gridline values 0..top in `n` equal steps. */
export const ticks = (top: number, n = 4) => Array.from({ length: n + 1 }, (_, i) => (top / n) * i)

/** Height of a value as a 0..1 share of the scale (clamped, never NaN). */
export function barFraction(value: number, top: number): number {
  if (!Number.isFinite(value) || !Number.isFinite(top) || top <= 0 || value <= 0) return 0
  return Math.min(1, value / top)
}

export interface ShareRow { key: string; label: string; value: number; pct: number; count: number }

/** Rows sorted by value (descending) with the share of the total, in percent. Rows without a value are dropped. */
export function shareRows(rows: DashBreakdownRow[], metric: SpendMetric): ShareRow[] {
  const val = (r: DashBreakdownRow) => (metric === 'cost' ? r.cost_usd : r.duration_ms)
  const list = rows.filter((r) => val(r) > 0)
  const total = list.reduce((a, r) => a + val(r), 0)
  return list
    .map((r) => ({ key: r.key, label: r.label, value: val(r), count: r.count, pct: total > 0 ? (val(r) / total) * 100 : 0 }))
    .sort((a, b) => b.value - a.value || a.label.localeCompare(b.label))
}

export interface ReasonShare { reason: string; count: number; pct: number }
export function reasonShares(reasons: DashFailureReason[]): ReasonShare[] {
  const total = reasons.reduce((a, r) => a + r.count, 0)
  return [...reasons]
    .sort((a, b) => b.count - a.count || a.reason.localeCompare(b.reason))
    .map((r) => ({ ...r, pct: total > 0 ? (r.count / total) * 100 : 0 }))
}

export const formatPct = (p: number) => (p > 0 && p < 1 ? '<1%' : `${Math.round(p)}%`)

/** [start, end) of the local calendar day `YYYY-MM-DD` as ISO strings, in the browser's zone (DST-safe).
 *  The end is clamped to `now` so a day that includes today is not a window in the future. */
export function dayRange(date: string, now = Date.now()): { from: string; to: string } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date)
  if (!m) return null
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])]
  const start = new Date(y, mo - 1, d).getTime()
  const next = new Date(y, mo - 1, d + 1).getTime()
  if (Number.isNaN(start)) return null
  const end = Math.min(next, Math.ceil(now / 60_000) * 60_000)
  if (end <= start) return null
  return { from: new Date(start).toISOString(), to: new Date(end).toISOString() }
}

/** "Mar 2" from `YYYY-MM-DD` (no zone shifting). */
export function dayLabel(date: string): string {
  const [y, m, d] = date.split('-').map(Number)
  if (!y || !m || !d) return date
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

