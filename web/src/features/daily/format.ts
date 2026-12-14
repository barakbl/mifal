import type { DailyStatus, DailySummary } from '@/lib/api/types'

export type Tone = 'ok' | 'warn' | 'bad' | 'busy'

/** The badge of a daily: label and tone. A daily the user ended before the scrum master did reads "Ended early". */
export function statusBadge(d: Pick<DailySummary, 'status' | 'ended_by'>): { label: string; tone: Tone } {
  const s: DailyStatus = d.status
  if (s === 'summary_failed') return { label: 'No summary', tone: 'bad' }
  if (s === 'summarizing') return { label: 'Summarizing', tone: 'busy' }
  if (s === 'starting' || s === 'running') return { label: 'In progress', tone: 'busy' }
  if (s === 'interrupted') return { label: 'Interrupted', tone: 'warn' }
  if (d.ended_by && d.ended_by !== 'scrum_master') return { label: 'Ended early', tone: 'warn' }
  return { label: 'Done', tone: 'ok' }
}

/** 14 min, 1 h 5 min, under a minute. */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null) return '—'
  if (seconds < 60) return 'under a min'
  const min = Math.round(seconds / 60)
  if (min < 60) return `${min} min`
  const h = Math.floor(min / 60)
  const m = min % 60
  return m ? `${h} h ${m} min` : `${h} h`
}

/** "Thu 11 Dec · 09:30" in the browser's time zone. */
export function formatWhen(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const day = d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
  const time = d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
  return `${day} · ${time}`
}

export function formatClock(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
}

/** "December 2026" */
export function monthLabel(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })
}

/** The rows in their given order, split into runs of the same month. */
export function groupByMonth<T extends { started_at: string }>(rows: T[]): { month: string; rows: T[] }[] {
  const out: { month: string; rows: T[] }[] = []
  for (const row of rows) {
    const month = monthLabel(row.started_at)
    const last = out[out.length - 1]
    if (last && last.month === month) last.rows.push(row)
    else out.push({ month, rows: [row] })
  }
  return out
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

const ENDED_BY: Record<string, string> = {
  scrum_master: 'the scrum master',
  user: 'a person',
  no_users: 'nobody was left in the daily',
  max_duration: 'the time limit',
  max_turns: 'the turn limit',
  usage_limit: 'the Claude usage limit',
  error: 'an error',
  interrupted: 'a restart',
}

/** "Daily ended by the scrum master · 14 min" */
export function endedLine(d: Pick<DailySummary, 'ended_by' | 'duration_s'>): string {
  const by = d.ended_by ? ENDED_BY[d.ended_by] ?? d.ended_by : null
  return `Daily ended${by ? ` by ${by}` : ''}${d.duration_s != null ? ` · ${formatDuration(d.duration_s)}` : ''}`
}

/**
 * "Since 09:12 today"-style label in the viewer's zone: "Since Tue 09:12" within a day, "Since Tue 9 Dec · 09:12" for an
 * older start (so a week-old window is not read as the previous Tuesday), or "Last 7 days" when the window is capped.
 */
export function windowLabel(since: string, capped: boolean, now: number = Date.now()): string {
  if (capped) return 'Last 7 days'
  const d = new Date(since)
  if (Number.isNaN(d.getTime())) return 'Since the last daily'
  if (now - d.getTime() > 24 * 3_600_000) return `Since ${formatWhen(since)}`
  return `Since ${d.toLocaleDateString('en-GB', { weekday: 'short' })} ${d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`
}

/** "2 h 05 m" / "12 m" for a time in milliseconds. */
export function formatMs(ms: number): string {
  const min = Math.round(ms / 60_000)
  if (min < 1) return 'under a min'
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, '0')} min`
}
