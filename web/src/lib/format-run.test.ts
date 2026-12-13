import { describe, expect, it } from 'vitest'
import { formatTokenSplit, formatTokenSummary, otherTokens, sumTokens, totalTokens } from './format-run'

// Run #729/2
const RUN = { input: 282, output: 54_104, cache_read: 7_083_451, cache_write: 784_848 }

describe('run tokens', () => {
  it('totals all four kinds', () => {
    expect(totalTokens(RUN)).toBe(7_922_685)
  })

  it('splits as fresh input, cache read, cache write, output', () => {
    expect(formatTokenSplit(RUN)).toBe('282 fresh input · 7.1M cache read · 785k cache write · 54k output')
    expect(formatTokenSummary(RUN)).toBe('7.9M tokens: 282 fresh input · 7.1M cache read · 785k cache write · 54k output')
  })

  it('shows every part, even a zero one', () => {
    expect(formatTokenSplit({ input: 5, output: 7, cache_read: 0, cache_write: 1500 })).toBe('5 fresh input · 0 cache read · 1.5k cache write · 7 output')
  })

  it('other = run minus steps, per kind, and the sums match exactly', () => {
    const steps = [
      { input: 200, output: 54_050, cache_read: 7_000_000, cache_write: 773_699 },
      { input: 40, output: 0, cache_read: 70_000, cache_write: 0 },
    ]
    const other = otherTokens(RUN, steps)
    expect(other).toEqual({ input: 42, output: 54, cache_read: 13_451, cache_write: 11_149 })
    expect(totalTokens(sumTokens(steps)) + totalTokens(other)).toBe(totalTokens(RUN))
  })

  it('never goes below 0', () => {
    expect(otherTokens({ input: 1, output: 1, cache_read: 1, cache_write: 1 }, [{ input: 5, output: 0, cache_read: 0, cache_write: 9 }]))
      .toEqual({ input: 0, output: 1, cache_read: 1, cache_write: 0 })
  })
})
