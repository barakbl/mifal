import { describe, expect, it } from 'vitest'
import { card } from './fixtures'
import { cardEta, etaSeconds, formatEta, lineCards, medianTurn, stepText, stepsRow, waitingText } from './mergeLine'

const NOW = Date.parse('2026-12-03T12:00:00Z')
const ago = (m: number) => new Date(NOW - m * 60_000).toISOString()

describe('ETA', () => {
  it('is hidden below 3 turns of history', () => {
    expect(medianTurn([600, 600])).toBeNull()
    expect(etaSeconds([600, 600], 2, 0)).toBeNull()
    expect(etaSeconds(undefined, 2, 0)).toBeNull()
  })
  it('uses the median of the last 10 turns', () => {
    const turns = [9000, 9000, 60, 100, 120, 140, 160, 180, 200, 220, 240, 260] // last 10: 60..260 -> median 170
    expect(medianTurn(turns)).toBe(170)
  })
  it('adds what remains of the current turn to one median per turn ahead', () => {
    expect(etaSeconds([600, 600, 600], 1, 240)).toBe(360)
    expect(etaSeconds([600, 600, 600], 3, 240)).toBe(360 + 1200)
    expect(etaSeconds([600, 600, 600], 1, 9000)).toBe(0)
  })
  it('formats as ~10m and ~1h 20m', () => {
    expect(formatEta(600)).toBe('~10m')
    expect(formatEta(4800)).toBe('~1h 20m')
    expect(formatEta(7200)).toBe('~2h')
    expect(formatEta(null)).toBeNull()
  })
})

describe('texts', () => {
  const c = (extra: object) => card(7, 'done', extra)
  it('step text carries the elapsed time', () => {
    expect(stepText(c({ merge_step: 'rebase', merge_step_started_at: ago(0) }), undefined, NOW)).toBe('Rebasing on main · 0m')
    expect(stepText(c({ merge_step: 'resolve', merge_step_started_at: ago(2) }), undefined, NOW)).toBe('Coder resolving a conflict · 2m')
    expect(stepText(c({ merge_step: 'tests', merge_step_started_at: ago(1) }), undefined, NOW)).toBe('Tests near the change · 1m')
    expect(stepText(c({ merge_step: 'merging' }), undefined, NOW)).toBe('Merging')
    expect(stepText(c({ merge_step: 'verify', merge_step_started_at: ago(3) }), undefined, NOW)).toBe('Verifying · 3m')
    expect(stepText(c({ merge_step: 'paused' }), undefined, NOW)).toBe('Paused: main is red')
  })
  it('CI text names the check and the typical time', () => {
    const ci = c({ merge_step: 'ci', merge_detail: 'Waiting for CI: test · 4m', merge_step_started_at: ago(4) })
    expect(stepText(ci, [540, 540, 540], NOW)).toBe('CI: test · 4m of ~9m')
    expect(stepText(ci, [540], NOW)).toBe('CI: test · 4m')
  })
  it('waiting texts', () => {
    expect(waitingText(c({ merge_step: 'queued', merge_line_pos: 2, merge_line_after: 330 }), undefined, NOW)).toBe('In line · 2nd (after #330)')
    expect(waitingText(c({ merge_step: 'queued', merge_line_pos: 2, merge_line_after: 330 }), [300, 300, 300], NOW)).toBe('In line · 2nd (after #330) · ~10m')
    expect(waitingText(c({ merge_state: 'train', merge_detail: 'after #5, stacked' }), undefined, NOW)).toBe('In line · after #5, stacked')
    expect(waitingText(c({ merge_step: 'stepped_aside', merge_line_pos: 1, merge_detail: 'Stepped aside: CI is flaky' }), undefined, NOW))
      .toBe('Stepped aside: CI is flaky; tries again at its turn')
  })
  it('cardEta subtracts the elapsed time for the card in turn', () => {
    expect(cardEta(c({ merge_line_pos: 1, merge_step_started_at: ago(4) }), [600, 600, 600], NOW)).toBe('~6m')
  })
  it('orders the line', () => {
    expect(lineCards([c({ number: 1, merge_line_pos: 2 }), card(2, 'done', {}), card(3, 'done', { merge_line_pos: 1 })]).map((x) => x.number)).toEqual([3, 1])
  })
})

describe('steps row', () => {
  it('marks done, current, later and skipped steps', () => {
    const row = stepsRow({ merge_step: 'ci', merge_state: 'merging' }, false, ['tests'])
    expect(row.map((s) => s.status)).toEqual(['done', 'skipped', 'current', 'todo'])
  })
})
