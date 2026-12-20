import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useUndoableDelete } from './useUndoableDelete'

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => { vi.useRealTimers() })

describe('useUndoableDelete', () => {
  it('sends once the wait is over', () => {
    const send = vi.fn()
    const { result } = renderHook(() => useUndoableDelete(send, 5000))
    act(() => result.current.start())
    expect(result.current.pending).toBe(true)
    act(() => { vi.advanceTimersByTime(4999) })
    expect(send).not.toHaveBeenCalled()
    act(() => { vi.advanceTimersByTime(1) })
    expect(send).toHaveBeenCalledTimes(1)
    expect(result.current.sent).toBe(true)
  })

  it('undo cancels it for good', () => {
    const send = vi.fn()
    const { result, unmount } = renderHook(() => useUndoableDelete(send, 5000))
    act(() => result.current.start())
    act(() => result.current.undo())
    act(() => { vi.advanceTimersByTime(10_000) })
    unmount()
    expect(send).not.toHaveBeenCalled()
    expect(result.current.pending).toBe(false)
  })

  it('leaving the page sends it at once, and only once', () => {
    const send = vi.fn()
    const { result, unmount } = renderHook(() => useUndoableDelete(send, 5000))
    act(() => result.current.start())
    unmount()
    act(() => { vi.advanceTimersByTime(10_000) })
    expect(send).toHaveBeenCalledTimes(1)
  })
})
