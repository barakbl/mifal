import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import type { MergeRules } from '@/lib/api/types'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, COLUMNS, run } from './fixtures'
import { MergeDialog } from './MergeDialog'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getMergeRules: vi.fn(), putMergeRules: vi.fn(), runMerge: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const RULES: MergeRules = { method: 'squash', levels: { low: 'auto', medium: 'review', high: 'review' } }

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/r/test/w/default']}>
        <Routes>
          <Route path="/r/:repo/w/:workflow" element={<MergeDialog open onOpenChange={vi.fn()} workflow="default" />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getMergeRules.mockResolvedValue(RULES)
})

describe('MergeDialog', () => {
  it('shows the rules per risk level and saves a change', async () => {
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    setup()
    const medium = await screen.findByTestId('rule-medium')
    expect(screen.getByTestId('rule-low-auto')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('rule-medium-review')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('merge-save')).toBeDisabled()
    await userEvent.click(medium.querySelector('[data-testid="rule-medium-auto"]')!)
    await userEvent.click(screen.getByTestId('rule-method-rebase'))
    await userEvent.click(screen.getByTestId('merge-save'))
    await waitFor(() => expect(m.putMergeRules).toHaveBeenCalled())
    expect(m.putMergeRules.mock.calls[0][2]).toEqual({ method: 'rebase', levels: { low: 'auto', medium: 'auto', high: 'review' } })
  })

  it('runs the manager and reports each outcome, saving pending rule changes first', async () => {
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    m.runMerge.mockResolvedValue({
      workflow: 'default',
      outcomes: [
        { number: 4, pr: 9, outcome: 'merged', detail: 'Merged with squash.' },
        { number: 5, pr: 10, outcome: 'conflict', detail: 'The PR has merge conflicts; a person needs to resolve them.' },
      ],
    })
    setup()
    await userEvent.click(await screen.findByTestId('rule-high-auto'))
    await userEvent.click(screen.getByTestId('merge-run'))
    expect(await screen.findByTestId('merge-outcome-4')).toHaveAttribute('data-outcome', 'merged')
    expect(screen.getByTestId('merge-outcome-5')).toHaveTextContent('Conflict')
    expect(screen.getByTestId('merge-outcome-5')).toHaveTextContent('merge conflicts')
    expect(m.putMergeRules).toHaveBeenCalledTimes(1)
    expect(m.runMerge).toHaveBeenCalledWith('test', 'default', undefined)
  })

  it('says so when there is nothing to merge', async () => {
    m.runMerge.mockResolvedValue({ workflow: 'default', outcomes: [] })
    setup()
    await userEvent.click(await screen.findByTestId('merge-run'))
    expect(await screen.findByTestId('merge-empty')).toBeInTheDocument()
  })
})

describe('card merge badge', () => {
  function renderCard(extra = {}) {
    const ctx = {
      workflow: 'default', columns: new Map(), actions: { setReviewed: vi.fn() }, openCard: vi.fn(), openRun: vi.fn(),
      openReview: vi.fn(), confirm: vi.fn(), dnd: false, runAction: vi.fn(),
    } as unknown as BoardCtxValue
    const c = card(7, 'done', {
      state: 'open', run: run({ ticket: '7', status: 'succeeded', current: [], pr: { number: 31, url: 'https://x/pull/31' } }), ...extra,
    })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider>
          <MemoryRouter>
            <BoardCtx.Provider value={ctx}>
              <IssueCardView card={c} column={COLUMNS.find((x) => x.id === 'done')} />
            </BoardCtx.Provider>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    )
    return ctx
  }

  it('shows the outcome and lets a person mark a task that needs review', async () => {
    const ctx = renderCard({ merge_state: 'needs_review', merge_reviewed: false })
    expect(screen.getByTestId('merge-state-7')).toHaveTextContent('Needs review')
    await userEvent.click(screen.getByTestId('mark-reviewed-7'))
    expect(ctx.actions.setReviewed).toHaveBeenCalledWith(7, true)
  })

  it('shows a conflict without the mark button', () => {
    renderCard({ merge_state: 'conflict' })
    expect(screen.getByTestId('merge-state-7')).toHaveTextContent('Conflict')
    expect(screen.queryByTestId('mark-reviewed-7')).toBeNull()
  })
})
