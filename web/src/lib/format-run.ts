// Shared formatting for runtime UI (board cards, run view). Pure functions + one live-clock hook.
import { useEffect, useState } from 'react'

/** 950 → "0.9s", 64_000 → "1m04s", 3_725_000 → "1h02m" */
export function formatDuration(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return '—'
  if (ms < 1000) return `${(ms / 1000).toFixed(1)}s`
  const s = Math.floor(ms / 1000)
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m${String(s % 60).padStart(2, '0')}s`
  const h = Math.floor(m / 60)
  return `${h}h${String(m % 60).padStart(2, '0')}m`
}

/** 0 → "$0.00", 0.004 → "<$0.01", 1.234 → "$1.23" */
export function formatCost(usd: number | null | undefined): string {
  if (usd == null || !Number.isFinite(usd)) return '—'
  if (usd > 0 && usd < 0.01) return '<$0.01'
  return `$${usd.toFixed(2)}`
}

/** 1234 → "1.2k", 1_500_000 → "1.5M" */
export function formatTokens(n: number | null | undefined): string {
  if (n == null) return '—'
  if (n < 1000) return String(n)
  if (n < 1_000_000) return `${(n / 1000).toFixed(n < 10_000 ? 1 : 0)}k`
  return `${(n / 1_000_000).toFixed(1)}M`
}

export interface TokenCounts { input: number; output: number; cache_read: number; cache_write: number }

/** Every token processed: fresh input + cache read + cache write + output. The one "total tokens" rule for every view. */
export function totalTokens(t: TokenCounts): number {
  return t.input + t.cache_read + t.cache_write + t.output
}

/** Sum of several token records. */
export function sumTokens(list: TokenCounts[]): TokenCounts {
  const z: TokenCounts = { input: 0, output: 0, cache_read: 0, cache_write: 0 }
  for (const t of list) {
    z.input += t.input; z.output += t.output; z.cache_read += t.cache_read; z.cache_write += t.cache_write
  }
  return z
}

/** Tokens on the run that no step carries (merge-stage and conflict calls): run minus the steps, per kind, never below 0. */
export function otherTokens(run: TokenCounts, steps: TokenCounts[]): TokenCounts {
  const s = sumTokens(steps)
  return {
    input: Math.max(0, run.input - s.input), output: Math.max(0, run.output - s.output),
    cache_read: Math.max(0, run.cache_read - s.cache_read), cache_write: Math.max(0, run.cache_write - s.cache_write),
  }
}

/** "282 fresh input · 7.1M cache read · 785k cache write · 54k output" (all four parts, even when 0). */
export function formatTokenSplit(t: TokenCounts): string {
  return `${formatTokens(t.input)} fresh input · ${formatTokens(t.cache_read)} cache read · ${formatTokens(t.cache_write)} cache write · ${formatTokens(t.output)} output`
}

/** "7.9M tokens: 282 fresh input · …" */
export function formatTokenSummary(t: TokenCounts): string {
  return `${formatTokens(totalTokens(t))} tokens: ${formatTokenSplit(t)}`
}

/** ms elapsed since an ISO timestamp (until `end` if given). */
export function elapsedMs(startIso: string | null | undefined, endIso?: string | null, now = Date.now()): number | null {
  if (!startIso) return null
  const start = Date.parse(startIso)
  if (Number.isNaN(start)) return null
  const end = endIso ? Date.parse(endIso) : now
  return Math.max(0, end - start)
}

/** Phase 5: working time of a run (start → finish or now) minus the time it waited at User reviews. */
export function runWorkMs(
  r: { started_at: string | null; finished_at: string | null; waited_ms?: number; waiting_since?: string | null },
  now = Date.now(),
): number | null {
  const total = elapsedMs(r.started_at, r.finished_at, now)
  if (total == null) return null
  const current = !r.finished_at && r.waiting_since ? (elapsedMs(r.waiting_since, null, now) ?? 0) : 0
  return Math.max(0, total - (r.waited_ms ?? 0) - current)
}

/** Time a run has spent waiting at User reviews so far (finished waits + the current one). */
export function runWaitedMs(
  r: { finished_at: string | null; waited_ms?: number; waiting_since?: string | null },
  now = Date.now(),
): number {
  const current = !r.finished_at && r.waiting_since ? (elapsedMs(r.waiting_since, null, now) ?? 0) : 0
  return (r.waited_ms ?? 0) + current
}

/** "just now", "5m ago", "3h ago", "2d ago" */
export function formatRelative(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return '—'
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return '—'
  const s = Math.round((now - t) / 1000)
  if (s < 45) return 'just now'
  const m = Math.round(s / 60)
  if (m < 60) return `${m}m ago`
  const h = Math.round(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.round(h / 24)}d ago`
}

/** Re-render every `intervalMs` while `active` (live elapsed timers). Returns Date.now(). */
export function useNow(active = true, intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    setNow(Date.now())
    const id = window.setInterval(() => setNow(Date.now()), intervalMs)
    return () => window.clearInterval(id)
  }, [active, intervalMs])
  return now
}
