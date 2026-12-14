import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { installMemoryStorage } from '@/features/review/testStorage'
import { claimIds } from './notifications'

const KEY = 'mifal-notified'
const DAY = 24 * 3600_000
const NOW = new Date('2026-12-15T10:00:00Z').getTime()
const stored = () => JSON.parse(localStorage.getItem(KEY) ?? '{}') as Record<string, number>

describe('notified ids', () => {
  beforeEach(() => { installMemoryStorage(); vi.useFakeTimers(); vi.setSystemTime(NOW) })
  afterEach(() => vi.useRealTimers())

  it('does not announce an item again after it waited more than 7 days', async () => {
    localStorage.setItem(KEY, JSON.stringify({ a: NOW - 8 * DAY }))
    expect(await claimIds(['a'])).toEqual([])
    expect(stored().a).toBe(NOW)
  })

  it('prunes an old id that is no longer listed', async () => {
    localStorage.setItem(KEY, JSON.stringify({ gone: NOW - 8 * DAY }))
    expect(await claimIds(['b'])).toEqual(['b'])
    expect(stored()).toEqual({ b: NOW })
  })

  it('the cap evicts unlisted ids, never listed ones', async () => {
    const m: Record<string, number> = { listed: NOW - 6 * DAY }
    for (let i = 0; i < 300; i++) m[`x${i}`] = NOW - 1000 - i
    localStorage.setItem(KEY, JSON.stringify(m))
    expect(await claimIds(['listed'])).toEqual([])
    expect(Object.keys(stored())).toHaveLength(300)
    expect('listed' in stored()).toBe(true)
    expect(await claimIds(['listed'])).toEqual([])
  })
})
