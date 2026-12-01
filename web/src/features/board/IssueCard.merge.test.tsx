import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { TooltipProvider } from '@/components/ui/tooltip'
import type { BoardCard } from '@/lib/api/types'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column, run } from './fixtures'
import { availableActions } from './lib'

vi.mock('@/lib/api/client', async (orig) => ({ ...(await orig<typeof import('@/lib/api/client')>()), api: {} }))

const pr = { number: 70, url: 'https://github.com/acme/widgets/pull/70' }
const finished = () => run({ ticket: '7', seq: 2, status: 'succeeded', current: [], pr })

function renderCard(c: BoardCard) {
  const openCard = vi.fn()
  const ctx = {
    workflow: 'default', columns: new Map(), actions: { setReviewed: vi.fn() }, openCard, openRun: vi.fn(),
    openReview: vi.fn(), confirm: vi.fn(), dnd: false, merge: true, runAction: vi.fn(),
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
  return openCard
}

describe('merge states on the card', () => {
  const failed = (extra: Partial<BoardCard> = {}) => card(7, 'done', {
    run: finished(), merge_state: 'merge_failed', merge_run_seq: 1,
    merge_detail: 'Merge failed: tests.\n/var/folders/xx/pytest-of-me/pytest-1\n5 failed',
    merge_summary: 'Tests failed after rebase: 5 failed in tests/test_move_rules.py', ...extra,
  })

  it('shows the summary, not the raw detail', () => {
    renderCard(failed())
    const el = screen.getByTestId('merge-detail-7')
    expect(el).toHaveTextContent('Tests failed after rebase: 5 failed in tests/test_move_rules.py')
    expect(el.textContent).not.toContain('/var/folders')
    expect(el.className).toContain('line-clamp-2')
  })

  it('falls back to the detail when the API sent no summary', () => {
    renderCard(failed({ merge_summary: null, merge_detail: 'Merge failed: x.' }))
    expect(screen.getByTestId('merge-detail-7')).toHaveTextContent('Merge failed: x.')
  })

  it('opens the run that owns the failed stage at its Merge section', async () => {
    const openCard = renderCard(failed())
    await userEvent.click(screen.getByRole('button', { name: /^Open #7/ }))
    expect(openCard).toHaveBeenCalledWith(7, { ticket: '7', seq: 1 }, '#merge')
  })

  it('a merging card says what it waits for and offers no Mark reviewed', () => {
    const c = card(7, 'done', { run: finished(), merge_state: 'merging', merge_detail: 'Waiting for CI: test · 6m' })
    renderCard(c)
    expect(screen.getByTestId('merge-wait-7')).toHaveTextContent('Waiting for CI: test · 6m')
    expect(screen.queryByText(/mark reviewed/i)).not.toBeInTheDocument()
    expect(availableActions(c, column('done', 'Done', 'done'), { merge: true })).not.toContain('mark_reviewed')
  })

  it('shows the explanations of needs-a-workflow and umbrellas as text', () => {
    renderCard(card(7, 'backlog', { needs_workflow: true, umbrella: true }))
    expect(screen.getByTestId('needs-workflow-hint-7')).toHaveTextContent(/Send it to Ready/)
    expect(screen.getByTestId('umbrella-hint-7')).toHaveTextContent(/Never runs/)
  })
})
