import { describe, expect, it } from 'vitest'
import { labEnded, labResult } from './fixtures'
import type { LabMeasureRef } from '@/lib/api/types'
import { amount, chartCaption, countsParts, measureView, points, rangeSentences, resultWords, runSummary, signedPoints, spanFor, ticketsLine, valueText } from './result'

const words = (kind: Parameters<typeof labEnded>[0], over = {}, plan = {}) => {
  const e = labEnded(kind, { id: 1, ...plan })
  return resultWords(e, { ...e.result!, ...over })
}

describe('points and signs', () => {
  it('takes the fraction x 100 with one decimal', () => {
    expect(points(0.095)).toBe(9.5)
    expect(points(-0.0004)).toBe(-0)
    expect(signedPoints(0.057)).toBe('+5.7')
    expect(signedPoints(-0.004)).toBe('\u22120.4')
    expect(signedPoints(0)).toBe('0.0')
  })
})

describe('resultWords', () => {
  it('says clear with the side and the size', () => {
    const w = words('clear')
    expect(w.title).toBe('Clear difference')
    expect(w.reason).toBe('High effort named the right files more often: 9.5 points better on average, and chance alone is an unlikely reason.')
    expect(w.meaning).toBe("The whole range is on B's side of zero, and the gain is large enough to matter.")
  })
  it('drops "large enough to matter" without a smallest difference', () => {
    expect(words('clear', {}, { min_difference: null }).meaning).toBe("The whole range is on B's side of zero.")
  })
  it('says leaning to B when the range touches zero', () => {
    const w = words('leaning')
    expect(w.title).toBe('Leaning to B')
    expect(w.reason).toBe('High effort looks better by 5.5 points, but the range still touches zero, so chance could explain it.')
  })
  it('says leaning to A with "worse"', () => {
    const w = words('leaning', { mean_difference: -0.04, low: -0.09, high: 0.01 })
    expect(w.title).toBe('Leaning to A')
    expect(w.reason).toContain('looks worse by 4 points')
    expect(w.meaning).toBe('A looks better, but the range still touches zero. Repeat it before you rely on it.')
  })
  it('says leaning with a range clear of zero in its own words', () => {
    const w = words('leaning', { mean_difference: 0.045, low: 0.01, high: 0.08 })
    expect(w.reason).toBe('High effort looks better by 4.5 points, but that is less than the smallest gain worth having.')
  })
  it('says chance could still explain a clear-of-zero lean that reaches the smallest gain', () => {
    const w = words('leaning', { mean_difference: 0.08, low: 0.01, high: 0.15 })
    expect(w.reason).toBe('High effort looks better by 8 points, but not by enough to rule out chance.')
    expect(w.meaning).toBe('B looks better, but chance could still explain it. Repeat it before you rely on it.')
  })
  it('does not name a smallest gain when there is none', () => {
    const w = words('leaning', { mean_difference: 0.03, low: 0.01, high: 0.05 }, { min_difference: null })
    expect(w.reason).toBe('High effort looks better by 3 points, but not by enough to rule out chance.')
  })
  it('says chance for a lean to A with a range clear of zero', () => {
    const w = words('leaning', { mean_difference: -0.03, low: -0.06, high: -0.01 })
    expect(w.reason).toBe('High effort looks worse by 3 points, but not by enough to rule out chance.')
    expect(w.meaning).toBe('A looks better, but chance could still explain it. Repeat it before you rely on it.')
  })
  it('says no difference with the smallest one worth having', () => {
    expect(words('no_difference_seen').reason).toBe('No difference worth having: on average the two sides are less than 5 points apart.')
  })
  it('says worse and not proven', () => {
    expect(words('worse').reason).toBe('High effort named the right files less often: 9.3 points worse on average.')
    expect(words('not_proven').reason).toBe('The tickets disagree too much to say which side is better.')
  })
  it('says when the Trial stopped early', () => {
    expect(words('clear', { stopped_early: true }).reason).toContain('The Trial stopped early, before all planned tickets.')
  })
  it('says the three self-check outcomes', () => {
    const passed = words('self_check')
    expect(passed.title).toBe('Self-check passed')
    expect(passed.reason).toBe('The Lab works as it should: two equal sides came out equal.')
    expect(passed.meaning).toBe('Both sides had the same setting. A real difference here would have meant that the Lab measures badly.')
    const failed = words('self_check', { verdict: 'clear' })
    expect(failed.title).toBe('Self-check failed')
    expect(failed.reason).toBe('Two equal sides came out different.')
    const unproven = words('self_check', { verdict: 'not_proven' })
    expect(unproven.title).toBe('Self-check not proven')
    expect(unproven.reason).toBe('The self-check could not show that two equal sides come out equal.')
  })
})

describe('the range sentence', () => {
  const e = { self_check: '' }
  it('names the side and the size, then the range with real minus signs', () => {
    expect(rangeSentences(e, labResult('worse'))).toEqual({ lead: 'B is 9.3 points worse on average.', rest: 'The real difference is most likely between \u221213.8 and \u22124.8.' })
  })
  it('says equal when the mean rounds to 0.0', () => {
    expect(rangeSentences(e, labResult('no_difference_seen', { mean_difference: 0.0003 })).lead).toBe('Both sides are equal on average.')
  })
  it('speaks of two sides apart for a self-check', () => {
    expect(rangeSentences({ self_check: 'same_against_same' }, labResult('self_check')).lead).toBe('The two sides are 0.1 points apart on average.')
  })
  it('leaves out the range without low and high, and everything without a mean', () => {
    expect(rangeSentences(e, labResult('clear', { low: null, high: null })).rest).toBe('')
    expect(rangeSentences(e, labResult('clear', { mean_difference: undefined }))).toEqual({ lead: '', rest: '' })
  })
})

describe('counts, caption and tickets', () => {
  it('reads the counts from the server', () => {
    expect(countsParts({ self_check: '' }, labResult('clear'))).toEqual({ who: 'B', better: 15, equal: 3, worse: 2, of: 20 })
    expect(countsParts({ self_check: 'x' }, labResult('clear'))?.who).toBe('Second side')
    expect(countsParts({ self_check: '' }, labResult('clear', { counts: undefined }))).toBeNull()
  })
  it('names the grey band only with a smallest difference', () => {
    expect(chartCaption(0.05)).toBe('Dot: average. Bar: where the real difference most likely is. Grey band: under 5 points, too small to matter.')
    expect(chartCaption(null)).toBe('Dot: average. Bar: where the real difference most likely is.')
  })
  it('counts the tickets and the ones left out', () => {
    expect(ticketsLine(labResult('clear'))).toBe('20 counted, 2 tickets left out.')
    expect(ticketsLine(labResult('clear', { left_out: [{ ticket: 5, reason: 'x' }] }))).toBe('20 counted, 1 ticket left out.')
    expect(ticketsLine(labResult('clear', { left_out: [] }))).toBe('20 counted, none left out.')
    expect(runSummary(labResult('clear'), 9.84)).toBe('20 tickets counted, $9.84 spent')
  })
})

// -- a measure where lower is better (#1460) ------------------------------------------------------------------------------------

const MINUS = '\u2212'
const MINUTES: LabMeasureRef = { id: 'plan_minutes', name: 'Planning time', unit: 'minutes', direction: 'lower' }

describe('a measure with its own unit and direction', () => {
  const lower = (kind: Parameters<typeof labEnded>[0], over = {}, plan = {}) => {
    const e = labEnded(kind, { id: 1, measure: MINUTES, min_difference: 0.5, ...plan })
    return { e, r: { ...e.result!, ...over }, words: resultWords(e, { ...e.result!, ...over }) }
  }

  it('reads a missing measure as file match: the words do not change', () => {
    expect(measureView(null)).toMatchObject({ id: 'file_match', fraction: true, lower: false, fileMatch: true })
    expect(measureView(undefined).unit).toBe('fraction')
    expect(measureView({ id: 'right_files', name: 'Right files', unit: 'fraction', direction: 'higher' }).fileMatch).toBe(true)
  })

  it('writes sizes and values in the unit of the measure', () => {
    const m = measureView(MINUTES)
    expect(amount(-1.5, m)).toBe('1.5 minutes')
    expect(amount(0.095, measureView(null))).toBe('9.5 points')
    expect(valueText(4.123, m)).toBe('4.12 minutes')
    expect(valueText(0.61, measureView(null))).toBe('61 %')
    expect(valueText(null, m)).toBe('\u2014')
  })

  it('a smaller number for B is "better": clear in neutral words, with the size in the unit', () => {
    const { words } = lower('clear', { mean_difference: -1.5, low: -2.1, high: -0.9 })
    expect(words.reason).toBe('High effort was better: 1.5 minutes lower on average, and chance alone is an unlikely reason.')
    expect(words.title).toBe('Clear difference')
  })

  it('a bigger number for B is "worse"', () => {
    expect(lower('worse', { mean_difference: 1.5, low: 0.9, high: 2.1 }).words.reason).toBe('High effort was worse: 1.5 minutes higher on average.')
  })

  it('leaning follows the direction: a smaller B leans to B, a bigger B leans to A', () => {
    expect(lower('leaning', { mean_difference: -0.4, low: -0.9, high: 0.1, leans: 'b' }).words.title).toBe('Leaning to B')
    expect(lower('leaning', { mean_difference: 0.4, low: -0.1, high: 0.9, leans: 'a' }).words.title).toBe('Leaning to A')
    expect(lower('leaning', { mean_difference: -0.4, low: -0.9, high: 0.1 }).words.reason).toBe('High effort looks better by 0.4 minutes, but the range still touches zero, so chance could explain it.')
    const toA = lower('leaning', { mean_difference: 0.4, low: -0.1, high: 0.9 }).words
    expect(toA.reason).toBe('High effort looks worse by 0.4 minutes, but the range still touches zero, so chance could explain it.')
    expect(toA.meaning).toContain('A looks better')
  })

  it('compares a gain with the smallest difference in the unit of the measure', () => {
    expect(lower('leaning', { mean_difference: -0.3, low: -0.5, high: -0.1 }).words.reason).toBe('High effort looks better by 0.3 minutes, but that is less than the smallest gain worth having.')
    expect(lower('no_difference_seen', { mean_difference: 0.1, low: -0.2, high: 0.3 }).words.reason).toBe('No difference worth having: on average the two sides are less than 0.5 minutes apart.')
  })

  it('the range sentence keeps the own sign and says which way is better', () => {
    const { e, r } = lower('clear', { mean_difference: -1.5, low: -2.1, high: -0.9 })
    expect(rangeSentences(e, r)).toEqual({ lead: 'B is 1.5 minutes lower on average, which is better.', rest: `The real difference is most likely between ${MINUS}2.1 and ${MINUS}0.9 minutes.` })
    const slower = lower('worse', { mean_difference: 1.5, low: 0.9, high: 2.1 })
    expect(rangeSentences(slower.e, slower.r).lead).toBe('B is 1.5 minutes higher on average, which is worse.')
  })

  it('file match keeps its own sentences', () => {
    const e = labEnded('clear', { id: 1 })
    expect(rangeSentences(e, e.result!).lead).toBe('B is 9.5 points better on average.')
    expect(chartCaption(0.05)).toBe('Dot: average. Bar: where the real difference most likely is. Grey band: under 5 points, too small to matter.')
  })

  it('the caption names the band in the unit', () => {
    expect(chartCaption(0.5, MINUTES)).toBe('Dot: average. Bar: where the real difference most likely is. Grey band: under 0.5 minutes, too small to matter.')
  })

  it('the scale of another unit is a round number, the same on both sides of 0', () => {
    expect(spanFor([-1.5, -2.1, -0.9, 0.5], false)).toBe(5)
    expect(spanFor([0.4], false)).toBe(0.5)
    expect(spanFor([0], false)).toBe(1)
    expect(spanFor([0.9], false)).toBe(1)
    expect(spanFor([7, null, undefined], false)).toBe(10)
    expect(spanFor([-12, 3], false)).toBe(20)
    expect(spanFor([0.095], true)).toBe(18) // a fraction keeps the rule of points
  })
})
