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

/** "8.0k read from cache · 1.5k written", or "" when the step used no cache. */
export function formatCacheTokens(t: { cache_read: number; cache_write: number }): string {
  if (t.cache_read + t.cache_write <= 0) return ''
  return `${formatTokens(t.cache_read)} read from cache · ${formatTokens(t.cache_write)} written`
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
