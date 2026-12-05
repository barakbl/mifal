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

export const formatUsd = (n: number | undefined | null): string => `$${(n ?? 0).toFixed(2)}`
