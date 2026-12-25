// The words of a result (#1421). Pure: the verdict, the counts, the range and the money come from the server; this file only chooses
// the sentences. docs/lab.md has the verdicts. It computes no statistic: a point is the server's fraction x 100.
import { formatCost } from '@/lib/format-run'
import type { LabExperimentDetail, LabResult, LabTicketRow } from '@/lib/api/types'
import { selfCheckName, sideName, verdictName } from './lib'

const MINUS = '\u2212'

/** The server's fraction as points, one decimal: 0.0953 -> 9.5 */
export const points = (fraction: number): number => Math.round(fraction * 1000) / 10

/** "9.5": an unsigned size in points. */
const size = (fraction: number) => String(Math.abs(points(fraction)))

/** "+5.7", "\u22120.4", "0.0": a signed point with a real minus sign. */
export function signedPoints(fraction: number): string {
  const p = points(fraction)
  return p > 0 ? `+${p.toFixed(1)}` : p < 0 ? `${MINUS}${Math.abs(p).toFixed(1)}` : '0.0'
}

/** "61 %" */
export const percent = (fraction: number | undefined): string => (typeof fraction === 'number' ? `${Math.round(fraction * 100)} %` : '\u2014')
/** "1.9 min" */
export const minutes = (m: number | undefined): string => (typeof m === 'number' ? `${Math.round(m * 10) / 10} min` : '\u2014')
export const money = (usd: number | undefined): string => (typeof usd === 'number' ? formatCost(usd) : '\u2014')

type Basis = Pick<LabExperimentDetail, 'change' | 'sides' | 'min_difference' | 'self_check'>

export interface ResultWords {
  /** the largest text of the step */
  title: string
  /** one plain sentence */
  reason: string
  /** the muted line under it */
  meaning: string
}

const hasRange = (r: LabResult) => typeof r.mean_difference === 'number'

/** The title, the reason and the meaning of a result, by verdict. A self-check speaks of the Lab, not of a setting. */
export function resultWords(e: Basis, r: LabResult): ResultWords {
  const mean = typeof r.mean_difference === 'number' ? r.mean_difference : 0
  const low = r.low
  const high = r.high
  const min = e.min_difference
  const stopped = r.stopped_early ? ' The Trial stopped early, before all planned tickets.' : ''

  if (e.self_check) {
    const same = 'Both sides had the same setting.'
    switch (r.verdict) {
      case 'no_difference_seen':
        return { title: selfCheckName(r.verdict), reason: `The Lab works as it should: two equal sides came out equal.${stopped}`, meaning: `${same} A real difference here would have meant that the Lab measures badly.` }
      case 'clear':
      case 'worse':
        return { title: selfCheckName(r.verdict), reason: `Two equal sides came out different.${stopped}`, meaning: 'This is chance or a fault in the Lab. Look at the plans before you trust another Trial.' }
      default:
        return { title: selfCheckName(r.verdict), reason: `The self-check could not show that two equal sides come out equal.${stopped}`, meaning: same }
    }
  }

  const title = verdictName(r.verdict, r)
  const b = sideName(e.change, e.sides, 'b') || 'B'
  const n = size(mean)
  const touchesZero = typeof low === 'number' && typeof high === 'number' ? low <= 0 && high >= 0 : true
  switch (r.verdict) {
    case 'clear':
      return {
        title,
        reason: `${b} named the right files more often: ${n} points better on average, and chance alone is an unlikely reason.${stopped}`,
        meaning: min == null ? "The whole range is on B's side of zero." : "The whole range is on B's side of zero, and the gain is large enough to matter.",
      }
    case 'leaning': {
      const toA = mean < 0
      const verb = toA ? 'worse' : 'better'
      const to = toA ? 'A' : 'B'
      if (touchesZero) {
        return { title, reason: `${b} looks ${verb} by ${n} points, but the range still touches zero, so chance could explain it.${stopped}`, meaning: `${to} looks better, but the range still touches zero. Repeat it before you rely on it.` }
      }
      // the range is clear of zero: the gain is only "too small" when B is ahead and the mean is under the smallest gain
      if (!toA && min != null && mean < min) {
        return { title, reason: `${b} looks ${verb} by ${n} points, but that is less than the smallest gain worth having.${stopped}`, meaning: `${to} looks better, but by less than the smallest difference worth having. Repeat it before you rely on it.` }
      }
      return { title, reason: `${b} looks ${verb} by ${n} points, but not by enough to rule out chance.${stopped}`, meaning: `${to} looks better, but chance could still explain it. Repeat it before you rely on it.` }
    }
    case 'no_difference_seen':
      return {
        title,
        reason: min == null ? `No difference worth having: on average the two sides are close together.${stopped}` : `No difference worth having: on average the two sides are less than ${size(min)} points apart.${stopped}`,
        meaning: 'Any difference is smaller than the smallest one worth having.',
      }
    case 'worse':
      return { title, reason: `${b} named the right files less often: ${n} points worse on average.${stopped}`, meaning: "The whole range is on A's side of zero. The change does harm." }
    case 'not_proven':
      return { title, reason: `The tickets disagree too much to say which side is better.${stopped}`, meaning: hasRange(r) ? 'The range is so wide that B could be better or worse. It needs more tickets.' : 'No ticket was measured on both sides, so there is nothing to say yet.' }
  }
}

/** "B is 9.5 points better on average." with the range after it; '' when the server sent no mean. */
export function rangeSentences(e: Pick<LabExperimentDetail, 'self_check'>, r: LabResult): { lead: string; rest: string } {
  if (typeof r.mean_difference !== 'number') return { lead: '', rest: '' }
  const p = points(r.mean_difference)
  const lead = e.self_check
    ? `The two sides are ${Math.abs(p)} points apart on average.`
    : p === 0 ? 'Both sides are equal on average.' : `B is ${Math.abs(p)} points ${p > 0 ? 'better' : 'worse'} on average.`
  const rest = typeof r.low === 'number' && typeof r.high === 'number' ? `The real difference is most likely between ${signedPoints(r.low)} and ${signedPoints(r.high)}.` : ''
  return { lead, rest }
}

/** "B was better on 15, equal on 3 and worse on 2 of 20 tickets" as parts, so the numbers can be bold. */
export function countsParts(e: Pick<LabExperimentDetail, 'self_check'>, r: LabResult) {
  const c = r.counts
  if (!c) return null
  return { who: e.self_check ? 'Second side' : 'B', better: c.b_better, equal: c.equal, worse: c.a_better, of: c.n }
}

/** The caption under the chart; the band is named only when the plan has a smallest difference. */
export function chartCaption(min: number | null): string {
  const base = 'Dot: average. Bar: where the real difference most likely is.'
  return min == null ? base : `${base} Grey band: under ${size(min)} points, too small to matter.`
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** "20 counted, 2 tickets left out." */
export function ticketsLine(r: LabResult): string {
  const out = r.left_out?.length ?? 0
  return `${r.n} counted, ${out === 0 ? 'none left out' : `${plural(out, 'ticket', 'tickets')} left out`}.`
}

/** "20 tickets counted, $9.84 spent" for the folded Run step. */
export function runSummary(r: LabResult, spent: number | null | undefined): string {
  return `${plural(r.n, 'ticket', 'tickets')} counted${spent == null ? '' : `, ${formatCost(spent)} spent`}`
}

/** The tickets of an ended Trial as the server listed them: counted first, then left out. */
export const countedRows = (rows: LabTicketRow[]) => rows.filter((r) => !r.left_out)
export const leftOutRows = (rows: LabTicketRow[]) => rows.filter((r) => !!r.left_out)

/** "16 counted, 1 ticket left out." */
export function rowsLine(rows: LabTicketRow[]): string {
  const out = leftOutRows(rows).length
  return `${countedRows(rows).length} counted, ${out === 0 ? 'none left out' : `${plural(out, 'ticket', 'tickets')} left out`}.`
}

/** "5 tickets counted, $7.17 spent" for the folded Run step of a stopped Trial, which has no result to count from. */
export function stoppedRunSummary(rows: LabTicketRow[], spent: number | null | undefined): string {
  return `${plural(countedRows(rows).length, 'ticket', 'tickets')} counted${spent == null ? '' : `, ${formatCost(spent)} spent`}`
}

/** "B better", "Equal", "B worse": B against A, by the server's outcome. */
export const OUTCOME_WORDS = { better: 'B better', equal: 'Equal', worse: 'B worse' } as const

/** The scale fits the result (owner, 25 December 2026): the same on both sides of 0, at least 18 points, then the next round 10, at most 100. */
const MIN_SPAN = 18
const MAX_SPAN = 100

export function spanFor(values: Array<number | null | undefined>): number {
  let far = 0
  for (const v of values) if (typeof v === 'number' && Number.isFinite(v)) far = Math.max(far, Math.abs(v) * 100)
  far = Math.round(far * 1e6) / 1e6 // 0.3 is 30 points, not 30.000000000000004
  return far <= MIN_SPAN ? MIN_SPAN : Math.min(MAX_SPAN, Math.ceil(far / 10) * 10)
}
