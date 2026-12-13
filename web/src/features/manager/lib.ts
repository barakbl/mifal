import type { ManagerEvent } from '@/lib/api/types'

export const KINDS = ['detected', 'decision', 'action', 'owner_choice', 'undo', 'resolved', 'error', 'digest'] as const

export const KIND_LABEL: Record<string, string> = {
  detected: 'Detected',
  decision: 'Decided',
  action: 'Acted (auto)',
  owner_choice: 'Owner chose',
  undo: 'Undone',
  resolved: 'Resolved',
  error: 'Error',
  draft: 'Draft',
  digest: 'Digest',
}

/** Undo is offered on what the manager or the owner's click applied, until it is taken back. */
export const canUndo = (e: ManagerEvent): boolean =>
  (e.kind === 'action' || e.kind === 'owner_choice') && e.data.undo?.undoable === true && !e.data.undone

/** The UTC day of an event ("2026-12-05"), the same day the server's summary uses. */
export const dayOf = (iso: string): string => {
  const t = Date.parse(iso)
  return Number.isNaN(t) ? iso.slice(0, 10) : new Date(t).toISOString().slice(0, 10)
}

/** Events newest first, grouped by UTC day (order kept). */
export function groupByDay(events: ManagerEvent[]): { day: string; events: ManagerEvent[] }[] {
  const out: { day: string; events: ManagerEvent[] }[] = []
  for (const e of events) {
    const day = dayOf(e.at)
    const last = out[out.length - 1]
    if (last && last.day === day) last.events.push(e)
    else out.push({ day, events: [e] })
  }
  return out
}

const DAY_MS = 86_400_000
/** The server's cap on `/manager/summary?days=` (digest.MAX_DAYS). */
export const MAX_SUMMARY_DAYS = 90
const MIN_SUMMARY_DAYS = 14

/** "Today" / "Yesterday" for the UTC day, else the date itself (days are UTC, like the server's summary). */
export function dayLabel(day: string, now: number = Date.now()): string {
  const today = new Date(now).toISOString().slice(0, 10)
  if (day === today) return 'Today'
  if (day === new Date(now - DAY_MS).toISOString().slice(0, 10)) return 'Yesterday'
  return day
}

/** How many days of summary cover the oldest loaded day (at least 14, at most the server's cap). */
export function summaryDays(oldestDay: string | undefined, now: number = Date.now()): number {
  const t = oldestDay ? Date.parse(oldestDay) : Number.NaN
  if (Number.isNaN(t)) return MIN_SUMMARY_DAYS
  const back = Math.floor((Date.parse(new Date(now).toISOString().slice(0, 10)) - t) / DAY_MS) + 1
  return Math.min(MAX_SUMMARY_DAYS, Math.max(MIN_SUMMARY_DAYS, back))
}

export const formatUsd = (n: number | undefined | null): string => `$${(n ?? 0).toFixed(2)}`
