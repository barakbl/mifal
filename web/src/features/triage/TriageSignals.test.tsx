import { act, render } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { applyServerEvent } from '@/lib/api/events'
import { BATCH_MS, TriageSignals } from './TriageSignals'

vi.mock('sonner', () => ({ toast: vi.fn() }))

beforeEach(() => {
  vi.clearAllMocks()
  vi.useFakeTimers()
})
afterEach(() => vi.useRealTimers())

function mount() {
  const router = createMemoryRouter([{ path: '*', element: <TriageSignals /> }], { initialEntries: ['/r/widgets'] })
  const utils = render(<RouterProvider router={router} />)
  return { router, ...utils }
}
const arrive = (qc: QueryClient, number: number, title: string) => applyServerEvent(qc, { type: 'triage_new', repo: 'widgets', number, title })

describe('TriageSignals', () => {
  it('toasts a new ticket with a View action that opens the triage list', async () => {
    const { router } = mount()
    const qc = new QueryClient()
    arrive(qc, 5, 'Refund webhook loops')
    expect(toast).not.toHaveBeenCalled()
    await act(async () => { await vi.advanceTimersByTimeAsync(BATCH_MS) })
    expect(toast).toHaveBeenCalledTimes(1)
    const [msg, opts] = vi.mocked(toast).mock.calls[0]
    expect(msg).toBe('New ticket: Refund webhook loops')
    await act(async () => { (opts!.action as unknown as { onClick: () => void }).onClick() })
    expect(router.state.location.pathname).toBe('/triage')
  })

  it('batches several arrivals into one toast', async () => {
    mount()
    const qc = new QueryClient()
    arrive(qc, 1, 'A')
    arrive(qc, 2, 'B')
    arrive(qc, 3, 'C')
    await act(async () => { await vi.advanceTimersByTimeAsync(BATCH_MS) })
    expect(toast).toHaveBeenCalledTimes(1)
    expect(vi.mocked(toast).mock.calls[0][0]).toBe('3 new tickets to triage')
  })

  it('stops listening when unmounted', async () => {
    const { unmount } = mount()
    unmount()
    arrive(new QueryClient(), 1, 'A')
    await act(async () => { await vi.advanceTimersByTimeAsync(BATCH_MS * 2) })
    expect(toast).not.toHaveBeenCalled()
  })
})
