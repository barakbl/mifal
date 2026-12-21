import { describe, expect, it } from 'vitest'
import { FAILED, makeScorecard, REWORK } from '../fixtures.challenger'
import { rows, verdict } from './challengerView'

describe('verdict', () => {
  it('is clean for a clean pass, rework for a pass that was not, failed for a failed run', () => {
    expect(verdict(makeScorecard())).toBe('clean')
    expect(verdict(makeScorecard(REWORK))).toBe('rework')
    expect(verdict(makeScorecard(FAILED))).toBe('failed')
  })
  it('is rework when clean_pass is unknown', () => {
    expect(verdict(makeScorecard({ clean_pass: 'unknown' }))).toBe('rework')
  })
})

describe('rows', () => {
  it('reads the failed class, the first cause and the earlier runs', () => {
    const v = rows(makeScorecard(FAILED))
    expect(v.failed).toEqual({ cls: 'the environment', cause: 'checks failed: tests', before: 2 })
  })
  it('sums the serious findings of every reviewer by outcome', () => {
    const v = rows(makeScorecard(REWORK))
    expect(v.serious).toEqual({ total: 2, outcomes: [['fixed', 1], ['not_confirmed', 1]] })
    expect(v.failedChecks).toEqual({ total: 2, by: [['tests', 2]] })
    expect(v.questions.by).toEqual([['owner', 2], ['coder_decides', 1]])
  })
  it('keeps unknown as null and never throws on a section that is the string "unknown"', () => {
    const v = rows({ result: 'unknown', plan: 'unknown', code: 'unknown', review: 'unknown', help: 'unknown', money: 'unknown', rework: 'unknown', clean_pass: 'unknown', rework_origin: 'unknown' })
    expect(v.planRounds).toBeNull()
    expect(v.codeRounds).toBeNull()
    expect(v.reviewRounds).toBeNull()
    expect(v.serious).toBeNull()
    expect(v.help.total).toBeNull()
    expect(v.byRole).toEqual([])
    expect(v.reworkShare).toBeNull()
    expect(v.originLabel).toBeNull()
  })
})
