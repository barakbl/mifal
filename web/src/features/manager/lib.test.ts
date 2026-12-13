import { describe, expect, it } from 'vitest'
import { dayLabel, summaryDays } from './lib'

const NOW = Date.parse('2026-12-05T01:00:00Z')

describe('dayLabel', () => {
  it('says Today and Yesterday for the UTC days, else the date', () => {
    expect(dayLabel('2026-12-05', NOW)).toBe('Today')
    expect(dayLabel('2026-12-04', NOW)).toBe('Yesterday')
    expect(dayLabel('2026-12-01', NOW)).toBe('2026-12-01')
  })
})

describe('summaryDays', () => {
  it('is 14 until the loaded days reach further back, and capped at 90', () => {
    expect(summaryDays(undefined, NOW)).toBe(14)
    expect(summaryDays('2026-12-01', NOW)).toBe(14)
    expect(summaryDays('2026-11-05', NOW)).toBe(31)
    expect(summaryDays('2025-01-01', NOW)).toBe(90)
  })
})
