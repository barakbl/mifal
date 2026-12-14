import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { putStepProgress } from '@/lib/api/stepProgress'
import { RepoScope } from '@/lib/repo'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column, run } from './fixtures'

describe('IssueCard while a Tests step runs (#833)', () => {
  it('shows the bar when the first progress comes by an event, not from the server', () => {
    const ctx = {
      workflow: 'default', columns: new Map(), actions: { setReviewed: vi.fn() }, openCard: vi.fn(), openRun: vi.fn(),
      openReview: vi.fn(), confirm: vi.fn(), dnd: false, merge: undefined, runAction: vi.fn(),
    } as unknown as BoardCtxValue
    const c = card(9, 'node:tests', { state: 'open', run: run({ ticket: '9', seq: 1, status: 'running', current: ['Run tests'] }) })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider>
          <MemoryRouter>
            <RepoScope repo="r1">
              <BoardCtx.Provider value={ctx}>
                <IssueCardView card={c} column={column('node:tests', 'Run tests', 'node')} />
              </BoardCtx.Provider>
            </RepoScope>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    )
    expect(screen.queryByRole('progressbar')).toBeNull()
    act(() => {
      putStepProgress('r1', '9', 1, '01-run-tests', {
        state: 'running', ahead: null, phase: 'tests', total: 10, done: 4, failed: 0, current: null, failures: [],
        updated_at: null, has_counts: true, running_since: null, last_move_at: null,
      })
    })
    expect(screen.getByRole('progressbar', { name: 'Tests progress' })).toBeTruthy()
  })
})
