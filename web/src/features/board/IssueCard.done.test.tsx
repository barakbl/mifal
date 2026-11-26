import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column, run } from './fixtures'

function renderDone(title: string) {
  const ctx = {
    workflow: 'default', columns: new Map(), actions: { setReviewed: vi.fn() }, openCard: vi.fn(), openRun: vi.fn(),
    openReview: vi.fn(), confirm: vi.fn(), dnd: false, merge: undefined, runAction: vi.fn(),
  } as unknown as BoardCtxValue
  const c = card(7, 'done', { state: 'open', run: run({ ticket: '7', status: 'succeeded', current: [] }) })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter>
          <BoardCtx.Provider value={ctx}>
            <IssueCardView card={c} column={column('done', title, 'done')} />
          </BoardCtx.Provider>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

describe('IssueCard in the final column', () => {
  it('shows the green Done text in a column titled Done', () => {
    renderDone('Done')
    expect(screen.getByText('Done')).toBeInTheDocument()
  })

  it('hides the Done text in a column titled Merge', () => {
    renderDone('Merge')
    expect(screen.queryByText('Done')).not.toBeInTheDocument()
  })
})
