// Pure helpers of the page of an autonomous umbrella (#1535): no React, so they are easy to test.
import type { ResultFindings, ResultLastCheck, ResultTicket, UmbrellaLogEntry, UmbrellaResult } from '@/lib/api/types'

/** "$58", "$0.4": whole dollars from ten up, else cents without trailing zeros. */
export function usd(v: number | null | undefined): string {
  if (v == null) return '—'
  const n = Math.round(v * 100) / 100
  return `$${n >= 10 ? Math.round(n) : n}`
}

export function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`
}

/** "9 hours", "40 minutes": the time between two ISO stamps, or '' when one is missing. */
export function duration(from: string | null, to: string | null): string {
  if (!from || !to) return ''
  const ms = Date.parse(to) - Date.parse(from)
  if (!Number.isFinite(ms) || ms < 0) return ''
  const min = Math.round(ms / 60_000)
  if (min < 60) return plural(Math.max(min, 1), 'minute', 'minutes')
  const h = Math.round(min / 60)
  return h < 48 ? plural(h, 'hour', 'hours') : plural(Math.round(h / 24), 'day', 'days')
}

export const STOP_TEXT: Record<string, string> = {
  green: 'Everything the gate checked is green.',
  no_progress: 'It stopped: the last rounds fixed nothing more.',
  rounds: 'It stopped after the most rounds it may run.',
  limit: 'It stopped at the limit.',
}

/** The first line of the result: the verdict. "Ready to merge. 1 check could not run." only when Approve is possible, every promise
 * a check covers is met, and the only problems are checks that could not run (and no approval was given back). */
export function headline(r: UmbrellaResult): string {
  const base = r.reason ? STOP_TEXT[r.reason] ?? '' : ''
  if (r.reason === 'green') return base
  const p = r.promises
  const ready =
    r.can_approve && r.not_met.length === 0 && p != null && p.total > 0 && p.unchecked === 0 && p.met + p.person === p.total &&
    r.problems.length > 0 && r.problems.every((x) => x.state === 'not_checked') && !r.problems.some((x) => x.id === 'approve:review')
  return ready ? `Ready to merge. ${plural(r.problems.length, 'check', 'checks')} could not run.` : base
}

/** The hint over the remarks: what Fix costs, from the last round's real numbers. */
export function fixCost(last: ResultLastCheck | null): string {
  const parts: string[] = []
  if (last?.usd != null) parts.push(usd(last.usd))
  if (last?.minutes != null) parts.push(plural(last.minutes, 'minute', 'minutes'))
  return `Fix runs the final check again${parts.length ? ` (last time: ${parts.join(', ')})` : ''}.`
}

/** "1 remark stays open." / "8 remarks stay open." */
export function openRemarks(n: number): string {
  return `${n === 1 ? '1 remark stays' : `${n} remarks stay`} open.`
}

/** "31 of 43 promises met", or '' before the contract is locked. */
export function promisesText(r: Pick<UmbrellaResult, 'promises'>): string {
  const p = r.promises
  return p ? `${p.met} of ${p.total} ${p.total === 1 ? 'promise' : 'promises'} met` : ''
}

const TEST_ID = /^(test:|cmd:|rest:|step:|install)/

/** What the summary says about the checks. "All tests green" only when the gate ended green, or ended with problems
 * none of which is about the tests; a check that did not run is never green. */
function problemParts(r: UmbrellaResult): string[] {
  const tests = r.problems.filter((p) => TEST_ID.test(p.id))
  const others = r.problems.filter((p) => !TEST_ID.test(p.id))
  const testRed = tests.filter((p) => p.state === 'not_met').length
  const testSkipped = tests.filter((p) => p.state !== 'not_met').length
  const otherRed = others.filter((p) => p.state === 'not_met').length
  const otherSkipped = others.length - otherRed
  const out: string[] = []
  // A base conflict ends the round before anything is run: the tests were not checked.
  const conflict = r.problems.some((p) => p.kind === 'conflict' || p.id === 'conflict')
  if (testRed > 0) out.push(plural(testRed, 'test problem', 'test problems'))
  else if (testSkipped > 0) out.push('tests not fully run')
  else if (conflict) out.push('tests not run')
  else if (r.reason === 'green' || r.reason === 'no_progress' || r.reason === 'rounds') out.push('all tests green')
  else out.push('tests not checked')
  if (otherRed > 0) out.push(plural(otherRed, 'other problem', 'other problems'))
  const notRun = otherSkipped + (testRed > 0 ? testSkipped : 0)
  if (notRun > 0) out.push(plural(notRun, 'check not run', 'checks not run'))
  return out
}

/** The summary on top of the result: the promises, the tests, the money and the time. */
export function summaryLine(r: UmbrellaResult): string {
  const parts: string[] = []
  const promises = promisesText(r)
  if (promises) parts.push(promises)
  parts.push(...problemParts(r))
  parts.push(r.limit_usd != null ? `${usd(r.spent_usd)} of ${usd(r.limit_usd)}` : usd(r.spent_usd))
  const took = duration(r.started_at, r.ended_at)
  if (took) parts.push(took)
  return parts.join(', ')
}

export type TicketLook = { label: string; tone: 'ok' | 'active' | 'warn' | 'fail' | 'idle' | 'aside' }

/** The state of a ticket as the owner reads it. "Set aside" is a state of its own. */
export function ticketLook(t: Pick<ResultTicket, 'state' | 'doing'>): TicketLook {
  if (t.state === 'merged') return { label: 'Merged', tone: 'ok' }
  if (t.state === 'set_aside') return { label: 'Set aside', tone: 'aside' }
  if (t.state === 'closed') return { label: 'Closed', tone: 'idle' }
  if (t.doing === 'in_lane') return { label: 'In a lane', tone: 'idle' }
  if (t.doing === 'running') return { label: 'Running', tone: 'active' }
  if (t.doing === 'merging') return { label: 'In the merge line', tone: 'active' }
  if (t.doing === 'merge_failed') return { label: 'Merge failed', tone: 'fail' }
  return { label: 'Waiting', tone: 'idle' }
}

/** Newest first. The log comes oldest first; equal stamps keep the later row first. */
export function newestFirst(entries: UmbrellaLogEntry[]): UmbrellaLogEntry[] {
  return entries
    .map((e, i) => ({ e, i }))
    .sort((a, b) => (a.e.at < b.e.at ? 1 : a.e.at > b.e.at ? -1 : b.i - a.i))
    .map((x) => x.e)
}

/** The most rows one Fix takes: the server's limit (`UmbrellaFixRequest.rows`). */
export const MAX_ROWS = 30

/** "14:05" on the 24-hour clock, for "Shown as of". */
export function clock(ms: number): string {
  const d = new Date(ms)
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

/** Every id a row of the result can be chosen by (rows that cannot be chosen are not in it). A choice whose row is gone is dropped. */
export function chooseableIds(r: UmbrellaResult): Set<string> {
  const ids = new Set<string>()
  for (const p of r.not_met) ids.add(p.id)
  for (const p of r.problems) if (p.state === 'not_met') ids.add(p.id)
  for (const p of r.person) ids.add(`person:${p.id}`)
  for (const c of r.contract_changes) if (!c.dropped) ids.add(c.id)
  for (const d of r.decided) if (d.yours) ids.add(d.id)
  for (const m of r.remarks) ids.add(m.id)
  for (const a of r.set_aside) ids.add(`aside:${a.ticket}`)
  return ids
}

/** What the one main button does: `approve` with nothing chosen and no words, else `fix`. */
export function barMode(chosen: number, words: string): 'approve' | 'fix' {
  return chosen > 0 || words.trim() !== '' ? 'fix' : 'approve'
}

export function fixLabel(chosen: number): string {
  return chosen > 0 ? `Fix ${chosen} chosen` : 'Fix'
}

/** #1585: "1 h 30 min", "12 min", "—" for a lane that never ran. */
export function laneTime(ms: number): string {
  const min = Math.round(ms / 60_000)
  if (min <= 0) return ms > 0 ? '1 min' : '—'
  if (min < 60) return `${min} min`
  const h = Math.floor(min / 60)
  return min % 60 === 0 ? `${h} h` : `${h} h ${min % 60} min`
}

/** #1585: "2 blocking, 3 smaller", "none", or "not reviewed" when no review finished. */
export function findingsText(f: ResultFindings | null): string {
  if (f == null) return 'not reviewed'
  if (f.blocking === 0 && f.smaller === 0) return 'none'
  return `${f.blocking} blocking, ${f.smaller} smaller`
}

/** #1585: the lanes show once the result is there to read: your turn, merging and done. */
export const LANE_PHASES = ['your_turn', 'merging', 'done']
