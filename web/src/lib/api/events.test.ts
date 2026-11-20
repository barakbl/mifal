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
    for (let i = 0; i < 20; i++) applyServerEvent(qc, { type: 'board', repo: 'a', workflow: null })
    applyServerEvent(qc, { type: 'runtime', repo: 'a' })
    expect(spy).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(200)
    const keys = spy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey))
    expect(keys.filter((k) => k === JSON.stringify(qk.board('a')))).toHaveLength(1)
    expect(keys).toContain(JSON.stringify(qk.runtime('a')))
  })

  it('a run event refreshes the record and its activity, not every step file', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'run', repo: 'a', ticket: '7', seq: 1 })
    await vi.advanceTimersByTimeAsync(200)
    const calls = spy.mock.calls.map((c) => c[0])
    expect(calls).toContainEqual({ queryKey: qk.run('a', '7', 1), exact: true })
    expect(calls).toContainEqual({ queryKey: qk.runEvents('a', '7', 1), exact: true })
    expect(calls.some((c) => c?.queryKey?.[5] === 'step')).toBe(false)
  })

  it('invalidates only the event\'s repo, plus the repos list for overview/switcher state', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'board', repo: 'b', workflow: null })
    await vi.advanceTimersByTimeAsync(200)
    const keys = spy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey))
    expect(keys).toContain(JSON.stringify(qk.board('b')))
    expect(keys).toContain(JSON.stringify(qk.repos))
    expect(keys.some((k) => k.includes('"a"'))).toBe(false)
  })

  it('a repos event refreshes the repo list only', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'repos' })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => c[0]?.queryKey)).toEqual([qk.repos])
  })
})
