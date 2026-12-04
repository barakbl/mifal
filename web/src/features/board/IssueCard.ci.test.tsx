import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column, run } from './fixtures'

function renderCard(ci: string | null) {
  const ctx = {
    workflow: 'default', columns: new Map(), actions: { setReviewed: vi.fn() }, openCard: vi.fn(), openRun: vi.fn(),
    openReview: vi.fn(), confirm: vi.fn(), dnd: false, merge: undefined, runAction: vi.fn(),
  } as unknown as BoardCtxValue
  const c = card(8, 'node:ci', { state: 'open', run: run({ ticket: '8', status: 'running', current: ['GitHub CI'], ci }) })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter>
          <BoardCtx.Provider value={ctx}>
            <IssueCardView card={c} column={column('node:ci', 'GitHub CI', 'node')} />
          </BoardCtx.Provider>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

describe('IssueCard while the GitHub CI step runs', () => {
  it('shows how many checks are done', () => {
    renderCard('Waiting for CI, 3 of 8')
    expect(screen.getByTestId('ci-line-8')).toHaveTextContent('Waiting for CI, 3 of 8')
  })

  it('shows no CI line when the run is not waiting for CI', () => {
    renderCard(null)
    expect(screen.queryByTestId('ci-line-8')).toBeNull()
  })
})
