import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column, run } from './fixtures'

function renderParked(reasons: string[], nothingFixed = false, extra: Record<string, unknown> = {}) {
  const ctx = {
    workflow: 'default', columns: new Map(), actions: { setReviewed: vi.fn() }, openCard: vi.fn(), openRun: vi.fn(),
    openReview: vi.fn(), confirm: vi.fn(), dnd: false, merge: undefined, runAction: vi.fn(),
  } as unknown as BoardCtxValue
  const review = { step_id: '09-not-done', node_name: 'Not done?', kind: 'not_done' as const, since: null, questions: 0, answered: false, comment_url: null, reasons, nothing_fixed: nothingFixed, ...extra }
  const c = card(7, 'review', { state: 'open', run: run({ ticket: '7', status: 'waiting', current: [], review }) })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter>
          <BoardCtx.Provider value={ctx}>
            <IssueCardView card={c} column={column('review', 'Review', 'review')} />
          </BoardCtx.Provider>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

describe('IssueCard parked as not done', () => {
  it('shows the first reason under the badge and how many more there are', () => {
    renderParked(["Criterion 2 doesn't apply", 'The handoff lists a deviation'])
    expect(screen.getByTestId('review-7')).toHaveTextContent('Not done?')
    expect(screen.getByTestId('review-reason-7')).toHaveTextContent("Criterion 2 doesn't apply (+1 more)")
  })

  it('says some of the ask may be missing, and only signals 3-4 say nothing was fixed', () => {
    renderParked(['A deviation affects criterion 2'])
    expect(screen.getByTestId('review-reason-7')).toHaveTextContent('Some of the ask may be missing: A deviation')
    cleanup()
    renderParked(['The ticket asks for a fix'], true)
    expect(screen.getByTestId('review-reason-7')).toHaveTextContent('It looks like nothing was fixed: The ticket')
  })
})

describe('IssueCard at Planner questions after Net first failed', () => {
  it('shows the Net first summary under the badge', () => {
    renderParked([], false, { kind: 'questions', questions: 2, net_first: 'Two surfaces have no test' })
    expect(screen.getByTestId('net-first-7')).toHaveTextContent('Net first: Two surfaces have no test')
  })
  it('shows nothing without it', () => {
    renderParked([], false, { kind: 'questions', questions: 2 })
    expect(screen.queryByTestId('net-first-7')).toBeNull()
  })
})
