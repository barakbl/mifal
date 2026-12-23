import { act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { makeIdea } from '../fixtures'
import { canShred, pickLine, SHRED_LINES } from './lib'
import { useShred } from './useShred'

const toastFn = vi.hoisted(() => Object.assign(vi.fn(), { error: vi.fn(), dismiss: vi.fn() }))
vi.mock('sonner', () => ({ toast: toastFn }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { deleteIdea: vi.fn() } }
})
const del = api.deleteIdea as unknown as ReturnType<typeof vi.fn>

const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
const MS = 5000

beforeEach(() => {
  vi.clearAllMocks()
  del.mockResolvedValue(undefined)
  vi.useFakeTimers()
})
afterEach(() => { vi.useRealTimers() })

describe('useShred', () => {
  it('hides the note at once and deletes it once the wait is over', async () => {
    const { result } = renderHook(() => useShred('widgets', MS), { wrapper })
    act(() => { result.current.shred(makeIdea(1)) })
    expect([...result.current.hidden]).toEqual([1])
    act(() => { vi.advanceTimersByTime(MS - 1) })
    expect(del).not.toHaveBeenCalled()
    await act(async () => { vi.advanceTimersByTime(1) })
    expect(del).toHaveBeenCalledExactlyOnceWith('widgets', 1)
    expect(toastFn.dismiss).toHaveBeenCalled()
    expect(result.current.hidden.size).toBe(0) // the list is refreshed, then the note is no longer hidden
  })

  it('shows a line of the list with Undo and no auto close', () => {
    const { result } = renderHook(() => useShred('widgets', MS), { wrapper })
    act(() => { result.current.shred(makeIdea(1, { title: 'Offline' })) })
    const [line, opts] = toastFn.mock.calls[0]
    expect(SHRED_LINES).toContain(line)
    expect(opts.duration).toBe(Infinity)
    expect(opts.description).toContain('Offline')
  })

  it('Undo brings the note back and nothing is ever deleted', async () => {
    const { result } = renderHook(() => useShred('widgets', MS), { wrapper })
    act(() => { result.current.shred(makeIdea(1)) })
    act(() => { result.current.undo(1) })
    expect(result.current.hidden.size).toBe(0)
    expect(toastFn.dismiss).toHaveBeenCalled()
    await act(async () => { vi.advanceTimersByTime(MS * 3) })
    expect(del).not.toHaveBeenCalled()
  })

  it('leaving the page deletes what is pending', () => {
    const { result, unmount } = renderHook(() => useShred('widgets', MS), { wrapper })
    act(() => { result.current.shred(makeIdea(1)) })
    unmount()
    expect(del).toHaveBeenCalledExactlyOnceWith('widgets', 1)
    expect(toastFn.dismiss).toHaveBeenCalled()
  })

  it('keeps several notes apart, each with its own wait', async () => {
    const { result } = renderHook(() => useShred('widgets', MS), { wrapper })
    act(() => { result.current.shred(makeIdea(1)) })
    act(() => { vi.advanceTimersByTime(2000) })
    act(() => { result.current.shred(makeIdea(2)) })
    expect([...result.current.hidden].sort()).toEqual([1, 2])
    await act(async () => { vi.advanceTimersByTime(3000) })
    expect(del.mock.calls).toEqual([['widgets', 1]])
    act(() => { result.current.undo(2) })
    await act(async () => { vi.advanceTimersByTime(10_000) })
    expect(del.mock.calls).toEqual([['widgets', 1]])
  })

  it('a second shred of the same note while it waits is ignored', () => {
    const { result } = renderHook(() => useShred('widgets', MS), { wrapper })
    act(() => { expect(result.current.shred(makeIdea(1))).toBe(true) })
    act(() => { expect(result.current.shred(makeIdea(1))).toBe(false) })
    expect(toastFn).toHaveBeenCalledTimes(1)
  })

  it('never shreds a note with a ticket', () => {
    const { result } = renderHook(() => useShred('widgets', MS), { wrapper })
    act(() => { expect(result.current.shred(makeIdea(1, { maturity: 'in_work', ticket_number: 4 }))).toBe(false) })
    expect(result.current.hidden.size).toBe(0)
    expect(toastFn).not.toHaveBeenCalled()
  })

  it('a failed delete shows the note again and says why', async () => {
    del.mockRejectedValue(new Error('disk full'))
    const { result } = renderHook(() => useShred('widgets', MS), { wrapper })
    act(() => { result.current.shred(makeIdea(1, { title: 'Offline' })) })
    await act(async () => { vi.advanceTimersByTime(MS) })
    expect(result.current.hidden.size).toBe(0)
    expect(toastFn.error).toHaveBeenCalledWith(expect.stringContaining('disk full'))
  })

  it('deletes in the repo of the shred, and hides only in that repo, after a switch', async () => {
    const { result, rerender } = renderHook(({ repo }) => useShred(repo, MS), { wrapper, initialProps: { repo: 'widgets' } })
    act(() => { result.current.shred(makeIdea(1)) })
    rerender({ repo: 'gadgets' })
    expect(del).not.toHaveBeenCalled() // the switch does not end the wait
    expect(result.current.hidden.size).toBe(0) // idea 1 of gadgets is a different idea
    await act(async () => { vi.advanceTimersByTime(MS) })
    expect(del).toHaveBeenCalledExactlyOnceWith('widgets', 1)
  })
})

describe('shred lib', () => {
  it('picks a line from the list, whatever the random number', () => {
    expect(pickLine(() => 0)).toBe(SHRED_LINES[0])
    expect(pickLine(() => 0.9999)).toBe(SHRED_LINES[SHRED_LINES.length - 1])
    expect(pickLine(() => 1)).toBe(SHRED_LINES[SHRED_LINES.length - 1])
  })

  it('a note with a ticket cannot be shredded', () => {
    expect(canShred(makeIdea(1))).toBe(true)
    expect(canShred(makeIdea(1, { maturity: 'closed' }))).toBe(true)
    expect(canShred(makeIdea(1, { maturity: 'in_work' }))).toBe(false)
    expect(canShred(makeIdea(1, { ticket_number: 3 }))).toBe(false)
    expect(canShred(makeIdea(1, { maturity: 'closed', ticket_numbers: [3, 4] }))).toBe(false)
  })
})
