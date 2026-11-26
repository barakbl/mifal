import { describe, expect, it } from 'vitest'
import { barFraction, dayRange, dayRuns, niceMax, reasonShares, shareRows, ticks } from './series'

const row = (key: string, cost_usd: number, duration_ms = 0) => ({ key, label: key, count: 1, cost_usd, duration_ms })

describe('bar scaling', () => {
  it('rounds the maximum up to a nice number and survives zero and NaN', () => {
    expect(niceMax(0)).toBe(1)
    expect(niceMax(Number.NaN)).toBe(1)
    expect(niceMax(1)).toBe(1)
    expect(niceMax(3)).toBe(5)
    expect(niceMax(7)).toBe(10)
    expect(niceMax(0.13)).toBeCloseTo(0.2)
    expect(niceMax(130)).toBe(200)
    expect(niceMax(21)).toBe(25)
  })
  it('ticks span 0..top and fractions are clamped', () => {
    expect(ticks(10, 2)).toEqual([0, 5, 10])
    expect(barFraction(5, 10)).toBe(0.5)
    expect(barFraction(50, 10)).toBe(1)
    expect(barFraction(1, 0)).toBe(0)
    expect(barFraction(Number.NaN, 10)).toBe(0)
  })
  it('counts every outcome of a day', () => {
    expect(dayRuns({ date: '2026-03-01', succeeded: 2, failed: 1, cancelled: 3, other: 4, cost_usd: 0 })).toBe(10)
  })
})

describe('shares', () => {
  it('sorts by value and the percentages add up to ~100', () => {
    const r = shareRows([row('a', 1), row('b', 3), row('c', 0)], 'cost')
    expect(r.map((x) => x.key)).toEqual(['b', 'a'])
    expect(r.reduce((a, x) => a + x.pct, 0)).toBeCloseTo(100)
    expect(r[0].pct).toBeCloseTo(75)
  })
  it('uses duration when asked and is empty without values', () => {
    expect(shareRows([row('a', 5, 10), row('b', 0, 30)], 'duration').map((x) => x.key)).toEqual(['b', 'a'])
    expect(shareRows([row('a', 0)], 'cost')).toEqual([])
    expect(shareRows([], 'cost')).toEqual([])
  })
  it('ranks failure reasons by count', () => {
    const r = reasonShares([{ reason: 'step_error', count: 1 }, { reason: 'retries_exhausted', count: 3 }])
    expect(r.map((x) => x.reason)).toEqual(['retries_exhausted', 'step_error'])
    expect(r[0].pct).toBe(75)
    expect(reasonShares([])).toEqual([])
  })
})

describe('dayRange', () => {
  const now = new Date(2026, 5, 20, 12, 0).getTime()
  it('spans one local day', () => {
    const r = dayRange('2026-03-01', now)!
    expect(new Date(r.from).getHours()).toBe(0)
    expect(new Date(r.to).getTime()).toBeGreaterThan(Date.parse(r.from))
    expect(new Date(r.to).getDate()).toBe(2)
  })
  it('is DST-safe: the end is the next local midnight, whatever the day length', () => {
    for (const d of ['2026-03-08', '2026-03-29', '2026-10-25', '2026-11-01']) {
      const r = dayRange(d, new Date(2026, 11, 31).getTime())!
      expect(new Date(r.from).getHours()).toBe(0)
      expect(new Date(r.to).getHours()).toBe(0)
    }
  })
  it('clamps today to now and rejects bad dates and the future', () => {
    const r = dayRange('2026-06-20', now)!
    expect(Date.parse(r.to)).toBe(Math.ceil(now / 60_000) * 60_000)
    expect(dayRange('2026-06-21', now)).toBeNull()
    expect(dayRange('nope', now)).toBeNull()
  })
})
