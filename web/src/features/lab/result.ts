// The words of a result (#1421). Pure: the verdict, the counts, the range and the money come from the server; this file only chooses
// the sentences. docs/lab.md has the verdicts. It computes no statistic: a point is the server's fraction x 100.
import { formatCost } from '@/lib/format-run'
import type { LabExperimentDetail, LabMeasureRef, LabResult, LabTicketRow } from '@/lib/api/types'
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
export const percent = (fraction: number | null | undefined): string => (typeof fraction === 'number' ? `${Math.round(fraction * 100)} %` : '\u2014')
/** "1.9 min" */
export const minutes = (m: number | null | undefined): string => (typeof m === 'number' ? `${Math.round(m * 10) / 10} min` : '\u2014')
export const money = (usd: number | null | undefined): string => (typeof usd === 'number' ? formatCost(usd) : '\u2014')

type Basis = Pick<LabExperimentDetail, 'change' | 'sides' | 'min_difference' | 'self_check' | 'own'> & { measure?: LabMeasureRef | null }

// -- the measure (#1460) ------------------------------------------------------------------------------------------------------
// The server sends the unit and the direction of the main measure (`measure`); absent it is file match, a fraction, higher is better.
// The numbers stay B minus A in the measure's own unit and sign. "Better" for a measure where lower is better is a negative difference.

/** How the page writes one measure. `fraction`: shown as points (0.095 is 9.5 points) or %; any other unit is shown as it is. */
export interface MeasureView { id: string; name: string; unit: string; lower: boolean; fraction: boolean; fileMatch: boolean }

const FILE_MATCH: MeasureView = { id: 'file_match', name: 'File match', unit: 'fraction', lower: false, fraction: true, fileMatch: true }

export function measureView(m: LabMeasureRef | null | undefined): MeasureView {
  if (!m) return FILE_MATCH
  return { id: m.id, name: m.name, unit: m.unit, lower: m.direction === 'lower', fraction: m.unit === 'fraction', fileMatch: m.id === 'file_match' || m.id === 'right_files' }
}

/** "1.5", "4": a number of a measure in its own unit, at most two decimals. */
const num = (v: number) => String(Math.round(v * 100) / 100)

/** An unsigned size in the measure's unit: "9.5 points", "1.5 minutes". */
export function amount(v: number, m: MeasureView): string {
  return m.fraction ? `${size(v)} points` : `${num(Math.abs(v))} ${m.unit}`
}

/** A signed number without its unit: "+5.7", "\u22121.5". */
function signed(v: number, m: MeasureView): string {
  if (m.fraction) return signedPoints(v)
  const r = Math.round(v * 100) / 100
  return r > 0 ? `+${r}` : r < 0 ? `${MINUS}${Math.abs(r)}` : '0'
}

/** One value of the measure: "61 %" for a fraction, "1.9 minutes" for another unit; a dash when there is none. */
export function valueText(v: number | null | undefined, m: MeasureView): string {
  if (typeof v !== 'number') return '\u2014'
  return m.fraction ? percent(v) : `${num(v)} ${m.unit}`
}

/** B is better when the difference is positive, or negative when lower is better. */
const better = (diff: number, m: MeasureView) => (m.lower ? diff < 0 : diff > 0)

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
  const T = e.own ? 'cases' : 'tickets'
  const stopped = r.stopped_early ? ` The Trial stopped early, before all planned ${T}.` : ''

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
  const m = measureView(e.measure)
  const n = amount(mean, m)
  const gain = m.lower ? -mean : mean // positive: B is better
  const touchesZero = typeof low === 'number' && typeof high === 'number' ? low <= 0 && high >= 0 : true
  switch (r.verdict) {
    case 'clear':
      return {
        title,
        reason: m.fileMatch ? `${b} named the right files more often: ${n} better on average, and chance alone is an unlikely reason.${stopped}` : `${b} was better: ${n} ${m.lower ? 'lower' : 'higher'} on average, and chance alone is an unlikely reason.${stopped}`,
        meaning: min == null ? "The whole range is on B's side of zero." : "The whole range is on B's side of zero, and the gain is large enough to matter.",
      }
    case 'leaning': {
      const toA = gain < 0
      const verb = toA ? 'worse' : 'better'
      const to = toA ? 'A' : 'B'
      if (touchesZero) {
        return { title, reason: `${b} looks ${verb} by ${n}, but the range still touches zero, so chance could explain it.${stopped}`, meaning: `${to} looks better, but the range still touches zero. Repeat it before you rely on it.` }
      }
      // the range is clear of zero: the gain is only "too small" when B is ahead and the mean is under the smallest gain
      if (!toA && min != null && gain < min) {
        return { title, reason: `${b} looks ${verb} by ${n}, but that is less than the smallest gain worth having.${stopped}`, meaning: `${to} looks better, but by less than the smallest difference worth having. Repeat it before you rely on it.` }
      }
      return { title, reason: `${b} looks ${verb} by ${n}, but not by enough to rule out chance.${stopped}`, meaning: `${to} looks better, but chance could still explain it. Repeat it before you rely on it.` }
    }
    case 'no_difference_seen':
      return {
        title,
        reason: min == null ? `No difference worth having: on average the two sides are close together.${stopped}` : `No difference worth having: on average the two sides are less than ${amount(min, m)} apart.${stopped}`,
        meaning: 'Any difference is smaller than the smallest one worth having.',
      }
    case 'worse':
      return { title, reason: m.fileMatch ? `${b} named the right files less often: ${n} worse on average.${stopped}` : `${b} was worse: ${n} ${m.lower ? 'higher' : 'lower'} on average.${stopped}`, meaning: "The whole range is on A's side of zero. The change does harm." }
    case 'not_proven':
      return { title, reason: `The ${T} disagree too much to say which side is better.${stopped}`, meaning: hasRange(r) ? `The range is so wide that B could be better or worse. It needs more ${T}.` : `No ${e.own ? 'case' : 'ticket'} was measured on both sides, so there is nothing to say yet.` }
  }
}

/** "B is 9.5 points better on average." with the range after it; '' when the server sent no mean. A measure with another unit says it as it is:
 *  "B is 1.5 minutes lower on average, which is better." */
export function rangeSentences(e: Pick<LabExperimentDetail, 'self_check'> & { measure?: LabMeasureRef | null }, r: LabResult): { lead: string; rest: string } {
  if (typeof r.mean_difference !== 'number') return { lead: '', rest: '' }
  const m = measureView(e.measure)
  const mean = r.mean_difference
  const zero = m.fraction ? points(mean) === 0 : Math.round(mean * 100) === 0
  let lead: string
  if (e.self_check) lead = `The two sides are ${amount(mean, m)} apart on average.`
  else if (zero) lead = 'Both sides are equal on average.'
  else if (m.fraction && !m.lower) lead = `B is ${amount(mean, m)} ${mean > 0 ? 'better' : 'worse'} on average.`
  else lead = `B is ${amount(mean, m)} ${mean < 0 ? 'lower' : 'higher'} on average, which is ${better(mean, m) ? 'better' : 'worse'}.`
  const unit = m.fraction ? '' : ` ${m.unit}`
  const rest = typeof r.low === 'number' && typeof r.high === 'number' ? `The real difference is most likely between ${signed(r.low, m)} and ${signed(r.high, m)}${unit}.` : ''
  return { lead, rest }
}

/** "B was better on 15, equal on 3 and worse on 2 of 20 tickets" as parts, so the numbers can be bold. */
export function countsParts(e: Pick<LabExperimentDetail, 'self_check'>, r: LabResult) {
  const c = r.counts
  if (!c) return null
  return { who: e.self_check ? 'Second side' : 'B', better: c.b_better, equal: c.equal, worse: c.a_better, of: c.n }
}

/** The caption under the chart; the band is named only when the plan has a smallest difference. */
export function chartCaption(min: number | null, measure?: LabMeasureRef | null): string {
  const m = measureView(measure)
  const base = 'Dot: average. Bar: where the real difference most likely is.'
  return min == null ? base : `${base} Grey band: under ${amount(min, m)}, too small to matter.`
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** "20 counted, 2 tickets left out." */
export function ticketsLine(r: LabResult, own = false): string {
  const out = r.left_out?.length ?? 0
  return `${r.n} counted, ${out === 0 ? 'none left out' : `${plural(out, own ? 'case' : 'ticket', own ? 'cases' : 'tickets')} left out`}.`
}

/** "20 tickets counted, $9.84 spent" for the folded Run step. */
export function runSummary(r: LabResult, spent: number | null | undefined, own = false): string {
  return `${plural(r.n, own ? 'case' : 'ticket', own ? 'cases' : 'tickets')} counted${spent == null ? '' : `, ${formatCost(spent)} spent`}`
}

/** The tickets of an ended Trial as the server listed them: counted first, then left out. */
export const countedRows = (rows: LabTicketRow[]) => rows.filter((r) => !r.left_out)
export const leftOutRows = (rows: LabTicketRow[]) => rows.filter((r) => !!r.left_out)

/** "16 counted, 1 ticket left out." */
export function rowsLine(rows: LabTicketRow[], own = false): string {
  const out = leftOutRows(rows).length
  return `${countedRows(rows).length} counted, ${out === 0 ? 'none left out' : `${plural(out, own ? 'case' : 'ticket', own ? 'cases' : 'tickets')} left out`}.`
}

/** "5 tickets counted, $7.17 spent" for the folded Run step of a stopped Trial, which has no result to count from. */
export function stoppedRunSummary(rows: LabTicketRow[], spent: number | null | undefined, own = false): string {
  return `${plural(countedRows(rows).length, own ? 'case' : 'ticket', own ? 'cases' : 'tickets')} counted${spent == null ? '' : `, ${formatCost(spent)} spent`}`
}

/** "B better", "Equal", "B worse": B against A, by the server's outcome. */
export const OUTCOME_WORDS = { better: 'B better', equal: 'Equal', worse: 'B worse' } as const

/** The scale fits the result (owner, 25 December 2026): the same on both sides of 0, at least 18 points, then the next round 10, at most 100. */
const MIN_SPAN = 18
const MAX_SPAN = 100

export function spanFor(values: Array<number | null | undefined>, fraction = true): number {
  if (!fraction) return niceSpan(values)
  let far = 0
  for (const v of values) if (typeof v === 'number' && Number.isFinite(v)) far = Math.max(far, Math.abs(v) * 100)
  far = Math.round(far * 1e6) / 1e6 // 0.3 is 30 points, not 30.000000000000004
  return far <= MIN_SPAN ? MIN_SPAN : Math.min(MAX_SPAN, Math.ceil(far / 10) * 10)
}

/** The scale of a measure that is not a fraction, in its own unit: the largest value rounded up to 1, 2 or 5 times a power of ten, so
 *  the same on both sides of 0 (a measure of 0 gets 1). */
function niceSpan(values: Array<number | null | undefined>): number {
  let far = 0
  for (const v of values) if (typeof v === 'number' && Number.isFinite(v)) far = Math.max(far, Math.abs(v))
  if (far <= 0) return 1
  const base = 10 ** Math.floor(Math.log10(far))
  const f = Math.round((far / base) * 1e6) / 1e6
  return Number(((f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * base).toPrecision(6))
}
