import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, renderHook, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import type { BoardCard, MergeOutcomeKind } from '@/lib/api/types'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column, run } from './fixtures'
import { availableActions } from './lib'
import { useRetryMerge } from './merge'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { runMerge: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), loading: vi.fn(() => 'tid') } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const pr = { number: 70, url: 'https://github.com/acme/widgets/pull/70' }
const finished = () => run({ ticket: '7', status: 'succeeded', current: [], pr })

function renderCard(c: BoardCard, merge = true) {
  const runAction = vi.fn()
  const ctx = {
    workflow: 'default', columns: new Map(), actions: { setReviewed: vi.fn() }, openCard: vi.fn(), openRun: vi.fn(),
    openReview: vi.fn(), confirm: vi.fn(), dnd: false, merge, runAction,
  } as unknown as BoardCtxValue
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter>
          <BoardCtx.Provider value={ctx}>
            <IssueCardView card={c} column={column('done', 'Done', 'done')} />
          </BoardCtx.Provider>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return runAction
}

beforeEach(() => vi.resetAllMocks())

describe('Retry merge on the card', () => {
  it.each(['merge_failed', 'sha_mismatch'] as MergeOutcomeKind[])('shows on a %s card and asks for that task only', async (state) => {
    const runAction = renderCard(card(7, 'done', { run: finished(), merge_state: state, merge_detail: 'Merge failed: the GitHub checks failed.' }))
    await userEvent.click(screen.getByTestId('retry-merge-7'))
    expect(runAction).toHaveBeenCalledWith('retry_merge', 7)
  })

  it.each([null, 'merged', 'merging', 'checks', 'needs_review'] as (MergeOutcomeKind | null)[])('is absent while the merge state is %s', (state) => {
    renderCard(card(7, 'done', { run: finished(), merge_state: state }))
    expect(screen.queryByTestId('retry-merge-7')).not.toBeInTheDocument()
  })

  it('is absent when the merge manager is off', () => {
    renderCard(card(7, 'done', { run: finished(), merge_state: 'merge_failed' }), false)
    expect(screen.queryByTestId('retry-merge-7')).not.toBeInTheDocument()
  })

  it('has Send back to Coder next to it, which asks for that task and is disabled with a reason while a run is active', async () => {
    const runAction = renderCard(card(7, 'done', { run: finished(), merge_state: 'merge_failed', merge_detail: 'Merge failed.' }))
    await userEvent.click(screen.getByTestId('send-back-7'))
    expect(runAction).toHaveBeenCalledWith('send_back', 7)
  })

  it('offers Send back to Coder, but no Retry merge, on a conflict card', async () => {
    const runAction = renderCard(card(7, 'done', { run: finished(), merge_state: 'conflict', merge_detail: "Can't merge: moving onto main conflicts in a.py" }))
    expect(screen.queryByTestId('retry-merge-7')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('send-back-7'))
    expect(runAction).toHaveBeenCalledWith('send_back', 7)
  })

  it('disables Send back to Coder with the reason when the PR is closed', () => {
    renderCard(card(7, 'done', { run: finished(), merge_state: 'merge_failed', state: 'closed' }))
    expect(screen.getByTestId('send-back-7')).toBeDisabled()
    expect(screen.getByTestId('send-back-reason-7')).toHaveTextContent('merged or closed')
  })

  it('is also an action of the overflow menu, only for a failed merge', () => {
    const col = column('done', 'Done', 'done')
    expect(availableActions(card(7, 'done', { run: finished(), merge_state: 'merge_failed' }), col, { merge: true })).toContain('retry_merge')
    expect(availableActions(card(7, 'done', { run: finished(), merge_state: 'merging' }), col, { merge: true })).not.toContain('retry_merge')
    expect(availableActions(card(7, 'done', { run: finished(), merge_state: 'merge_failed' }), col, { merge: false })).not.toContain('retry_merge')
  })
})

describe('useRetryMerge', () => {
  function setup() {
    const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/r/test/w/default']}>
          <Routes><Route path="/r/:repo/w/:workflow" element={children} /></Routes>
        </MemoryRouter>
      </QueryClientProvider>
    )
    return renderHook(() => useRetryMerge('default'), { wrapper })
  }

  it('calls the merge API with the task number and toasts that it started', async () => {
    m.runMerge.mockResolvedValue({ workflow: 'default', outcomes: [{ number: 7, pr: 70, outcome: 'merging', detail: '' }] })
    const { result } = setup()
    await result.current(7)
    expect(m.runMerge).toHaveBeenCalledWith(expect.anything(), 'default', 7)
    await waitFor(() => expect(toast.success).toHaveBeenCalled())
  })

  it('toasts the outcome text when it did not start', async () => {
    m.runMerge.mockResolvedValue({ workflow: 'default', outcomes: [{ number: 7, pr: 70, outcome: 'checks', detail: 'CI failed: test.' }] })
    const { result } = setup()
    await result.current(7)
    expect(toast.error).toHaveBeenCalledWith('#7: Checks not passing', { id: 'tid', description: 'CI failed: test.' })
  })

  it('toasts an API error', async () => {
    m.runMerge.mockRejectedValue(new Error('boom'))
    const { result } = setup()
    await result.current(7)
    expect(toast.error).toHaveBeenCalledWith('Could not retry the merge of #7', { id: 'tid', description: 'boom' })
  })
})
