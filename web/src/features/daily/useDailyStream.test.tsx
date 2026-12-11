import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import { entry, view } from './testData'
import { BACKOFF_MAX_MS, BACKOFF_START_MS, useDailyStream } from './useDailyStream'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDaily: vi.fn() } }
})
const getDaily = api.getDaily as unknown as ReturnType<typeof vi.fn>

class FakeSource {
  static all: FakeSource[] = []
  onopen: (() => void) | null = null
  onmessage: ((m: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  closed = false
  url: string
  constructor(url: string) { this.url = url; FakeSource.all.push(this) }
  close() { this.closed = true }
  send(frame: unknown) { this.onmessage?.({ data: JSON.stringify(frame) }) }
}
const make = (u: string) => new FakeSource(u) as unknown as EventSource

const VIEW = view({ entries: [entry(1), entry(2)] })

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return renderHook(() => useDailyStream('widgets', 7, 'u1', make), {
    wrapper: ({ children }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>,
  })
}

describe('useDailyStream', () => {
  beforeEach(() => { vi.stubGlobal('EventSource', FakeSource); FakeSource.all = []; getDaily.mockResolvedValue(VIEW); vi.useFakeTimers({ shouldAdvanceTime: true }) })
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

  it('opens the stream after the last entry of the loaded daily', async () => {
    const { result } = setup()
    await waitFor(() => expect(FakeSource.all).toHaveLength(1))
    expect(FakeSource.all[0].url).toBe('/api/repos/widgets/dailies/7/events?after=2&user_id=u1')
    act(() => { FakeSource.all[0].onopen?.() })
    expect(result.current.connection).toBe('live')
  })

  it('on error: banner state, reopen with backoff from the cursor, no duplicate and no loss', async () => {
    const { result } = setup()
    await waitFor(() => expect(FakeSource.all).toHaveLength(1))
    const first = FakeSource.all[0]
    act(() => { first.onopen?.(); first.send({ type: 'entry', entry: entry(3) }) })
    act(() => { first.onerror?.() })
    expect(first.closed).toBe(true)
    expect(result.current.connection).toBe('reconnecting')
    act(() => { vi.advanceTimersByTime(BACKOFF_START_MS) })
    expect(FakeSource.all).toHaveLength(2)
    expect(FakeSource.all[1].url).toContain('after=3')
    act(() => {
      const second = FakeSource.all[1]
      second.onopen?.()
      second.send({ type: 'entry', entry: entry(3) }) // replayed
      second.send({ type: 'entry', entry: entry(4) })
    })
    expect(result.current.connection).toBe('live')
    expect(result.current.live.entries.map((e) => e.id)).toEqual([1, 2, 3, 4])
  })

  it('the backoff doubles up to its cap', async () => {
    setup()
    await waitFor(() => expect(FakeSource.all).toHaveLength(1))
    let delay = BACKOFF_START_MS
    for (let i = 0; i < 6; i++) {
      const src = FakeSource.all[FakeSource.all.length - 1]
      act(() => { src.onerror?.() })
      const before = FakeSource.all.length
      act(() => { vi.advanceTimersByTime(delay - 1) })
      expect(FakeSource.all).toHaveLength(before)
      act(() => { vi.advanceTimersByTime(1) })
      expect(FakeSource.all).toHaveLength(before + 1)
      delay = Math.min(delay * 2, BACKOFF_MAX_MS)
    }
    expect(delay).toBe(BACKOFF_MAX_MS)
  })

  it('stops retrying when the daily is gone (404)', async () => {
    const { result } = setup()
    await waitFor(() => expect(FakeSource.all).toHaveLength(1))
    getDaily.mockRejectedValue(new HttpError(404, 'not found'))
    act(() => { FakeSource.all[0].onerror?.() })
    await waitFor(() => expect(result.current.connection).toBe('failed'))
    act(() => { vi.advanceTimersByTime(BACKOFF_MAX_MS * 2) })
    expect(FakeSource.all).toHaveLength(1)
  })

  it('a final state closes the stream and is not reopened', async () => {
    const { result } = setup()
    await waitFor(() => expect(FakeSource.all).toHaveLength(1))
    const src = FakeSource.all[0]
    act(() => { src.send({ type: 'state', status: 'done', speaking: null, waiting_for: [], present: 0 }); src.onerror?.() })
    expect(src.closed).toBe(true)
    expect(result.current.connection).toBe('ended')
    act(() => { vi.advanceTimersByTime(BACKOFF_MAX_MS * 2) })
    expect(FakeSource.all).toHaveLength(1)
  })

  it('does not open a stream for a daily that is already over', async () => {
    getDaily.mockResolvedValue({ ...VIEW, state: { ...VIEW.state, status: 'done' } })
    const { result } = setup()
    await waitFor(() => expect(result.current.connection).toBe('ended'))
    expect(FakeSource.all).toHaveLength(0)
  })

  it('closes the stream on unmount', async () => {
    const { unmount } = setup()
    await waitFor(() => expect(FakeSource.all).toHaveLength(1))
    unmount()
    expect(FakeSource.all[0].closed).toBe(true)
  })
})
