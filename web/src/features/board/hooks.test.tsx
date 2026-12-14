import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { useBoardActions } from './hooks'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { markReady: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn() }) }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/r/test/w/default']}>
        <Routes><Route path="/r/:repo/w/:workflow" element={children} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

beforeEach(() => vi.resetAllMocks())

describe('markReady in-flight guard', () => {
  it('sends one request for two calls on the same ticket while the first is pending, and frees the ticket after', async () => {
    let finish: (v: unknown) => void = () => {}
    m.markReady.mockImplementation(() => new Promise((resolve) => { finish = resolve }))
    const { result } = renderHook(() => useBoardActions('default'), { wrapper })
    let first: Promise<void> = Promise.resolve()
    act(() => { first = result.current.markReady(7) })
    await waitFor(() => expect(result.current.markingReady?.has(7)).toBe(true))
    await act(async () => { await result.current.markReady(7) }) // the menu action, while the card button's request runs
    expect(m.markReady).toHaveBeenCalledTimes(1)
    await act(async () => { finish({ columns: [], cards: [] }); await first })
    expect(result.current.markingReady?.has(7)).toBe(false)
  })

  it('lets another ticket go meanwhile', async () => {
    m.markReady.mockImplementation(() => new Promise(() => {}))
    const { result } = renderHook(() => useBoardActions('default'), { wrapper })
    act(() => { void result.current.markReady(7) })
    act(() => { void result.current.markReady(8) })
    await waitFor(() => expect(m.markReady).toHaveBeenCalledTimes(2))
  })
})
