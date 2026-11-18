import { afterEach, describe, expect, it, vi } from 'vitest'
import { QueryClient } from '@tanstack/react-query'
import { applyServerEvent } from './events'
import { qk } from './client'

describe('applyServerEvent', () => {
  afterEach(() => vi.useRealTimers())

  it('coalesces bursts into one invalidation per query key', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    for (let i = 0; i < 20; i++) applyServerEvent(qc, { type: 'board' })
    applyServerEvent(qc, { type: 'runtime' })
    expect(spy).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(200)
    const keys = spy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey))
    expect(keys.filter((k) => k === JSON.stringify(qk.board))).toHaveLength(1)
    expect(keys).toContain(JSON.stringify(qk.runtime))
  })

  it('a run event refreshes the record and its activity, not every step file', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'run', ticket: '7', seq: 1 })
    await vi.advanceTimersByTimeAsync(200)
    const calls = spy.mock.calls.map((c) => c[0])
    expect(calls).toContainEqual({ queryKey: qk.run('7', 1), exact: true })
    expect(calls).toContainEqual({ queryKey: qk.runEvents('7', 1), exact: true })
    expect(calls.some((c) => c?.queryKey?.[3] === 'step')).toBe(false)
  })
})
