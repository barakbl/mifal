import { parseTime } from '@/features/workflows/format'
import type { ToggleState, ToggleView } from '@/lib/api/types'

export const CLEANUP_AFTER_DAYS = 14
/** The reserved repo id of mifal's own toggles ("mifal (this server)"): its rows route to `/api/features`. */
export const MIFAL_REPO = '@mifal'
/** where mifal's own tickets and PRs live (the Ticket / PR cells link there) */
export const MIFAL_GITHUB = 'https://github.com/barakbl/mifal'
export const MIFAL_NAME = 'mifal (this server)'
/** mifal runs on one machine: on means on, so there is no `testers` state. */
export const MIFAL_STATES: ToggleState[] = ['off', 'on']
export const MACHINE_LABEL = 'this machine'
export const STATES: { value: ToggleState; label: string }[] = [
  { value: 'off', label: 'Off' },
  { value: 'testers', label: 'Testers' },
  { value: 'on', label: 'On' },
]

/** On for 14 days or more: the toggle and its old code path are due for removal. */
export function cleanupDue(t: ToggleView, now = Date.now()): boolean {
  if (t.state !== 'on') return false
  const changed = parseTime(t.changed_at)
  return !Number.isNaN(changed) && now - changed >= CLEANUP_AFTER_DAYS * 86_400_000
}

/** "3d", "5h", "12m": a compact age for the table. */
export function age(iso: string, now = Date.now()): string {
  const t = parseTime(iso)
  if (Number.isNaN(t)) return '–'
  const s = Math.max(0, Math.round((now - t) / 1000))
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m`
  if (s < 86_400) return `${Math.round(s / 3600)}h`
  return `${Math.floor(s / 86_400)}d`
}
