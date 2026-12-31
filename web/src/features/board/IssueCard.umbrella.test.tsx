import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import { useIsMobile } from '@/hooks/use-mobile'
import type { BoardCard, FinalPr, SubTicket } from '@/lib/api/types'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column } from './fixtures'

vi.mock('@/hooks/use-mobile', () => ({ useIsMobile: vi.fn() }))
vi.mock('@/lib/api/client', async (orig) => ({
  ...(await orig<typeof import('@/lib/api/client')>()),
  api: { retryIntegration: vi.fn(() => Promise.resolve({ ok: true, message: 'Checking again' })) },
}))

const BRANCH = 'mifal/umbrella-951'
const sub = (number: number, stack_state: SubTicket['stack_state']): SubTicket => ({
  number, title: `Sub ${number}`, url: `https://github.com/acme/widgets/issues/${number}`, state: 'open', stack_state, blocked_by: [], stack_on: null, run_seq: null, pr: null, stack_hold: null,
})
const subs = [952, 957, 959, 960, 962, 963].map((n) => sub(n, 'in_branch'))
const finalPr = (extra: Partial<FinalPr> = {}): FinalPr => ({
  number: 964, url: 'https://github.com/acme/widgets/pull/964', state: 'waiting_ci', ci_done: 6, ci_total: 10, branch: BRANCH, ...extra,
})
const umbrella = (extra: Partial<BoardCard> = {}) => card(951, 'done', {
  umbrella: true, tracking: true, sub_done: 0, sub_total: 6, sub_tickets: subs, umbrella_mode: 'integrated', umbrella_phase: 'merging',
  umbrella_branch: BRANCH, branch_done: 6, branch_total: 6, final_pr: finalPr(), merge_group: 'line', ...extra,
})

function renderCard(c: BoardCard) {
  const ctx = { workflow: 'default', repo: 'acme/widgets', columns: new Map(), actions: {}, openCard: vi.fn(), openRun: vi.fn(), dnd: false, merge: true, runAction: vi.fn() } as unknown as BoardCtxValue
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
}

describe.each([['360 px phone', true], ['desktop', false]])('an integrated umbrella in its final stage, %s', (_name, mobile) => {
  beforeEach(() => { vi.mocked(useIsMobile).mockReturnValue(mobile) })

  it('shows the final PR row with its CI progress and a link to GitHub', () => {
    renderCard(umbrella())
    const row = screen.getByTestId('final-pr-951')
    expect(row).toHaveTextContent('Final PR #964 · CI 6/10 · merges when green')
    const link = screen.getByRole('link', { name: 'Final PR #964 on GitHub' })
    expect(link).toHaveAttribute('href', 'https://github.com/acme/widgets/pull/964')
    expect(link).toHaveAttribute('rel', 'noreferrer noopener')
    expect(link.className).toContain('max-md:min-h-11')
  })

  it('counts the sub-tickets in the branch, and after the merge as merged', () => {
    renderCard(umbrella())
    expect(screen.getByTestId('umbrella-951')).toHaveTextContent('6/6 in branch')
    expect(screen.getByTestId('umbrella-951')).not.toHaveTextContent('Tracking')
  })

  it('says In branch on each sub-ticket, never Ready to merge, and the bar follows the count', () => {
    renderCard(umbrella())
    expect(screen.queryByText('Ready to merge')).toBeNull()
    expect(screen.getAllByTestId('stack-chip-in_branch')).toHaveLength(6)
    expect(screen.getAllByText('In branch')).toHaveLength(6)
    expect(screen.getByTestId('stack-progress')).toHaveTextContent('6/6 in branch')
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '6')
  })

  it('lets the branch chip wrap instead of cutting it off', () => {
    renderCard(umbrella())
    const chip = screen.getByTestId('umbrella-mode-951')
    expect(chip).toHaveTextContent(`Run as one on ${BRANCH}`)
    expect(chip.querySelector('.truncate')).toBeNull()
    expect(chip.querySelector('.break-words')).not.toBeNull()
  })

  it('your turn: the gate ended and the final PR waits for the owner', () => {
    renderCard(umbrella({ final_pr: finalPr({ state: 'needs_review', ci_done: null, ci_total: null }), umbrella_phase: 'your_turn', merge_group: null }))
    expect(screen.getByTestId('umbrella-mode-951')).toHaveTextContent(`Run as one on ${BRANCH}: ready for you`)
  })

  it('merged: 6/6 merged', () => {
    renderCard(umbrella({ final_pr: finalPr({ state: 'merged' }), umbrella_phase: 'closing' }))
    expect(screen.getByTestId('umbrella-951')).toHaveTextContent('6/6 merged')
    expect(screen.getByTestId('final-pr-951')).toHaveTextContent('merged')
  })

  it('stuck: the row offers Check again', async () => {
    renderCard(umbrella({ final_pr: finalPr({ state: 'stuck', ci_done: null, ci_total: null }), umbrella_phase: 'stuck', merge_group: null }))
    await userEvent.click(screen.getByRole('button', { name: /Check again/ }))
    expect(api.retryIntegration).toHaveBeenCalledWith('acme/widgets', 951)
  })
})

describe('an autonomous umbrella (#1535)', () => {
  beforeEach(() => { vi.mocked(useIsMobile).mockReturnValue(true) })
  const auto = (extra: Partial<NonNullable<BoardCard['autonomous']>> = {}, over: Partial<BoardCard> = {}) =>
    umbrella({ umbrella_phase: 'subs', final_pr: null, autonomous: { promises_met: 31, promises_total: 43, your_turn: false, run_seq: 4, ...extra }, ...over })

  it('says how many promises are met', () => {
    renderCard(auto())
    expect(screen.getByTestId('autonomous-promises')).toHaveTextContent('31 of 43 promises')
    expect(screen.queryByTestId('autonomous-your-turn')).toBeNull()
  })

  it('says the contract is being written before it is locked', () => {
    renderCard(auto({ promises_met: null, promises_total: null }))
    expect(screen.getByTestId('autonomous-promises')).toHaveTextContent('Contract is being written')
  })

  it('says Your turn when the result waits, and the final PR waits for the decision', () => {
    renderCard(auto({ your_turn: true }, { umbrella_phase: 'your_turn', final_pr: finalPr({ state: 'needs_review', ci_done: null, ci_total: null }) }))
    expect(screen.getByTestId('autonomous-your-turn')).toHaveTextContent('Your turn')
    expect(screen.getByTestId('final-pr-951')).toHaveTextContent('waits for your decision')
    expect(screen.getByTestId('final-pr-951')).not.toHaveTextContent('needs your mark')
  })

  it('#1571: an umbrella on hold has an "On hold" chip, and Your turn can stand next to it', () => {
    renderCard(auto({ on_hold: true }))
    expect(screen.getByTestId('autonomous-on-hold')).toHaveTextContent('On hold')
    expect(screen.queryByTestId('autonomous-your-turn')).toBeNull()
    renderCard(auto({ on_hold: true, your_turn: true }))
    expect(screen.getAllByTestId('autonomous-on-hold')).toHaveLength(2)
    expect(screen.getByTestId('autonomous-your-turn')).toBeInTheDocument()
  })

  it('a card without the flag has none of it', () => {
    renderCard(umbrella())
    expect(screen.queryByTestId('autonomous-951')).toBeNull()
  })
})

describe.each([['360 px phone', true], ['desktop', false]])('a step of a lane (#1582), %s', (_name, mobile) => {
  beforeEach(() => { vi.mocked(useIsMobile).mockReturnValue(mobile) })

  function renderStep(c: BoardCard, openIssue = vi.fn()) {
    const ctx = { workflow: 'default', repo: 'acme/widgets', columns: new Map(), actions: {}, openCard: vi.fn(), openRun: vi.fn(), openIssue, dnd: false, merge: true, runAction: vi.fn() } as unknown as BoardCtxValue
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider>
          <MemoryRouter>
            <BoardCtx.Provider value={ctx}>
              <IssueCardView card={c} column={column('backlog', 'Backlog', 'backlog')} />
            </BoardCtx.Provider>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    )
    return openIssue
  }

  it('says "Step 2 of lane #123" and the number opens the ticket of the lane', async () => {
    const open = renderStep(card(72, 'backlog', { lane: { ticket: 123, step: 2, steps: 3 } }))
    expect(screen.getByTestId('lane-72')).toHaveTextContent('Step 2 of lane #123')
    await userEvent.click(screen.getByTestId('lane-open'))
    expect(open).toHaveBeenCalledWith(123)
    expect(screen.getByTestId('lane-open').className).toContain('max-md:min-h-11')
  })

  it('a ticket that is no step has no such line', () => {
    renderStep(card(73, 'backlog', { lane: null }))
    expect(screen.queryByTestId('lane-73')).toBeNull()
  })
})
