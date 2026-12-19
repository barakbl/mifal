import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { TooltipProvider } from '@/components/ui/tooltip'
import { CardMenu } from './CardMenu'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column } from './fixtures'
import { RepoScope } from '@/lib/repo'
import type { BoardCard } from '@/lib/api/types'

const m = vi.hoisted(() => ({ oneMoreRound: vi.fn(), listWorkflows: vi.fn().mockResolvedValue([]) }))
vi.mock('@/lib/api/client', async (orig) => ({ ...(await orig<typeof import('@/lib/api/client')>()), api: m }))

const failedRun = (reason: string) =>
  ({ ticket: '8', status: 'failed', current: [], error: { reason, message: 'm', step: '04-coder' } }) as unknown as NonNullable<BoardCard['run']>

function open(reason: string) {
  const runAction = vi.fn()
  const ctx = { workflow: 'default', columns: new Map(), actions: {}, runAction, merge: false } as unknown as BoardCtxValue
  const c = card(8, 'failed', { run: failedRun(reason) })
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TooltipProvider>
        <MemoryRouter>
          <RepoScope repo="r">
            <BoardCtx.Provider value={ctx}>
              <CardMenu card={c} column={column('failed', 'Failed', 'failed')} />
            </BoardCtx.Provider>
          </RepoScope>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return runAction
}

describe('One more round in the card menu', () => {
  beforeEach(() => m.oneMoreRound.mockReset())

  it('shows when the server says an open PR is there, and runs the action', async () => {
    m.oneMoreRound.mockResolvedValue({ available: true, pr: 9, note: '- [blocking] x' })
    const runAction = open('retries_exhausted')
    await userEvent.click(screen.getByTestId('card-menu-8'))
    await userEvent.click(await screen.findByTestId('action-one_more_round'))
    expect(runAction).toHaveBeenCalledWith('one_more_round', 8)
    expect(screen.queryByTestId('action-resume')).toBeNull()
  })

  it('is hidden when the server says it is not available', async () => {
    m.oneMoreRound.mockResolvedValue({ available: false, pr: null, note: '' })
    open('retries_exhausted')
    await userEvent.click(screen.getByTestId('card-menu-8'))
    await screen.findByTestId('action-retry_scratch')
    await waitFor(() => expect(m.oneMoreRound).toHaveBeenCalled())
    expect(screen.queryByTestId('action-one_more_round')).toBeNull()
  })

  it('is not offered for another failure', async () => {
    open('step_error')
    await userEvent.click(screen.getByTestId('card-menu-8'))
    await screen.findByTestId('action-resume')
    expect(screen.queryByTestId('action-one_more_round')).toBeNull()
    expect(m.oneMoreRound).not.toHaveBeenCalled()
  })
})
