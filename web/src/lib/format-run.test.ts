import { describe, expect, it } from 'vitest'
import { formatCacheTokens } from './format-run'

describe('formatCacheTokens', () => {
  it('is empty when the step used no cache', () => {
    expect(formatCacheTokens({ cache_read: 0, cache_write: 0 })).toBe('')
  })

  it('shows the cache read and the cache write', () => {
    expect(formatCacheTokens({ cache_read: 212_000, cache_write: 61_000 })).toBe('212k read from cache · 61k written')
    expect(formatCacheTokens({ cache_read: 0, cache_write: 1500 })).toBe('0 read from cache · 1.5k written')
  })
})
