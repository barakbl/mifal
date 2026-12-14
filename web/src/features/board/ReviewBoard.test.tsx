import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import type { Board, StepDetail } from '@/lib/api/types'
import { REPOS } from '@/test/repos'
import BoardPage from './BoardPage'
import { makeReviewBoard } from './fixtures'
import { availableActions, canDropOn, isDraggable, planDrop } from './lib'
import { formatWaiting, reviewBadgeText } from '@/features/review/lib'
import { installMemoryStorage } from '@/features/review/testStorage'

vi.mock('@/features/runs/RunSheet', () => ({
  RunSheet: ({ ticket, seq }: { ticket: string; seq: number }) => <div data-testid="run-sheet">{ticket}/{seq}</div>,
}))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getWorkflowBoard: vi.fn(), getRuntime: vi.fn(), moveIssue: vi.fn(), cancelIssue: vi.fn(), retryIssue: vi.fn(), getIssue: vi.fn(),
      listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(), listRuns: vi.fn(), listRepos: vi.fn(), getStep: vi.fn(), answerReview: vi.fn(), closeReview: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const wfSummary = (id: string, review: number) => ({
  meta: { id, name: id === 'default' ? 'Development' : id, description: 'd', type: 'dev', created_at: '2026-11-01T00:00:00Z', active_version: 1, filter_labels: [] },
  latest_version: 1, has_draft: false, draft_updated_at: null, node_count: 4, issues: [],
  counts: { workflow: id, name: id, type: 'dev', active_version: 1, backlog: 0, ready: 0, running: 0, failed: 0, in_review: 0, review, done: 0 },
})
const TYPES = [{ id: 'dev', name: 'Development', icon: 'code', color: 'blue', builtin: true, has_template: true, template_count: 1 }]

const reviewStep = (over: Partial<StepDetail> = {}): StepDetail => ({
  step: {} as StepDetail['step'], output: null, trace_lines: 0, diff_files: null, verdict: null, result: null,
  review: {
    kind: 'questions', questions: ['Which format?', 'Which timezone?', 'Include seconds?'], source_step: null, instructions: 'Answer what you can.', comment_id: 1,
    comment_at: null, answers: [], note: '', answered_at: null, answered_by: null, answer_source: null, closed: false,
  },
  ...over,
} as StepDetail)

function setup(board: Board, mobile = false) {
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({
    matches: mobile && q.includes('max-width'), media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(),
  })) as unknown as typeof window.matchMedia
  Element.prototype.scrollIntoView = vi.fn()
  Element.prototype.scrollTo = vi.fn()
  window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  m.getWorkflowBoard.mockResolvedValue(board)
  m.getRuntime.mockResolvedValue(board.runtime)
  m.listWorkflows.mockResolvedValue([wfSummary('default', 2), wfSummary('bugs', 0)])
  m.listWorkflowTypes.mockResolvedValue(TYPES)
  m.listRuns.mockResolvedValue([])
  m.listRepos.mockResolvedValue(REPOS)
  m.getStep.mockResolvedValue(reviewStep())
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={['/r/test/w/default']}>
            <Routes><Route path="/r/:repo/w/:workflow" element={<BoardPage />} /></Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  installMemoryStorage()
})

describe('review helpers', () => {
  it('formats badges and waiting time', () => {
    expect(reviewBadgeText('questions', 3)).toBe('Questions · 3')
    expect(reviewBadgeText('verify', 0)).toBe('Verify task')
    expect(reviewBadgeText('approval', 0)).toBe('Review')
    const now = Date.parse('2026-11-18T12:00:00Z')
    expect(formatWaiting(new Date(now - 3 * 86_400_000).toISOString(), now)).toBe('waiting 3d')
    expect(formatWaiting(new Date(now - 5 * 3_600_000).toISOString(), now)).toBe('waiting 5h')
    expect(formatWaiting(new Date(now - 12 * 60_000).toISOString(), now)).toBe('waiting 12m')
  })

  it('review cards are not draggable, nothing drops into or out of the column', () => {
    const b = makeReviewBoard()
    const review = b.columns.find((c) => c.kind === 'review')!
    const card20 = b.cards.find((c) => c.number === 20)!
    const backlogCard = b.cards.find((c) => c.number === 1)!
    expect(isDraggable(review)).toBe(false)
    expect(canDropOn(b, backlogCard, review)).toBe(false)
    expect(canDropOn(b, card20, b.columns.find((c) => c.kind === 'backlog')!)).toBe(false)
    expect(planDrop(b, card20, b.columns.find((c) => c.kind === 'backlog')!, null)).toBeNull()
    expect(planDrop(b, card20, b.columns.find((c) => c.kind === 'ready')!, null)).toBeNull()
  })

  it('menu actions: Answer for waiting cards, not once answered', () => {
    const b = makeReviewBoard()
    const col = b.columns.find((c) => c.kind === 'review')
    expect(availableActions(b.cards.find((c) => c.number === 20)!, col)).toEqual(expect.arrayContaining(['answer', 'back_to_triage']))
    expect(availableActions(b.cards.find((c) => c.number === 22)!, col)).not.toContain('answer')
    expect(availableActions(b.cards.find((c) => c.number === 20)!, col)).not.toContain('cancel_run')
  })
})

describe('Review column: environment problem', () => {
  it('labels the chip', async () => {
    const b = makeReviewBoard()
    setup({
      ...b,
      cards: b.cards.map((c) => (c.number === 21 && c.run?.review ? { ...c, run: { ...c.run, review: { ...c.run.review, kind: 'environment' as const, node_name: 'Environment problem' } } } : c)),
    })
    const chip = await within(await screen.findByTestId('card-21')).findByText('Environment problem')
    expect(chip).toHaveAttribute('data-kind', 'environment')
    expect(reviewBadgeText('environment', 0)).toBe('Environment problem')
  })
})

describe('Review column', () => {
  it('renders the column with badges, waiting time and Resuming…', async () => {
    setup(makeReviewBoard())
    const col = await screen.findByTestId('column-review')
    expect(within(col).getByRole('heading', { name: 'Review' })).toBeInTheDocument()
    expect(screen.getByTestId('count-review')).toHaveTextContent('3')
    const q = within(screen.getByTestId('card-20'))
    expect(q.getByText('Questions · 3')).toBeInTheDocument()
    expect(q.getByTestId('review-waiting')).toHaveTextContent(/^waiting \d+d$/)
    expect(q.getByTestId('answer-20')).toBeInTheDocument()
    expect(within(screen.getByTestId('card-21')).getByText('Verify task')).toBeInTheDocument()
    const resuming = within(screen.getByTestId('card-22'))
    expect(resuming.getByText('Resuming…')).toBeInTheDocument()
    expect(resuming.queryByTestId('answer-22')).not.toBeInTheDocument()
    expect(resuming.queryByText('Queued')).not.toBeInTheDocument()
  })

  it('shows the empty state', async () => {
    const b = makeReviewBoard()
    setup({ ...b, cards: b.cards.filter((c) => c.column !== 'review') })
    expect(await screen.findByText('Nothing waiting for you')).toBeInTheDocument()
    expect(screen.getByText('Runs that need an answer or a check land here.')).toBeInTheDocument()
  })

  it('risk badges on every card with a risk, with the note as accessible name; research progress', async () => {
    setup(makeReviewBoard())
    const low = await screen.findByTestId('risk-20')
    expect(low).toHaveAttribute('data-risk', 'low')
    expect(low).toHaveAccessibleName('Low risk: Pure formatting change')
    expect(screen.getByTestId('risk-21')).toHaveAttribute('data-risk', 'high')
    expect(screen.getByTestId('risk-23')).toHaveAttribute('data-risk', 'medium')
    expect(screen.getByTestId('research-23')).toHaveTextContent('Research 4/6')
    expect(screen.queryByTestId('risk-1')).not.toBeInTheDocument()
  })

  it('shows a count dot on workflow tabs with cards waiting', async () => {
    setup(makeReviewBoard())
    expect(await screen.findByTestId('workflow-tab-review-default')).toHaveTextContent('2')
    expect(screen.queryByTestId('workflow-tab-review-bugs')).not.toBeInTheDocument()
  })

  it('Answer opens the review panel with the questions and sends the answers', async () => {
    m.answerReview.mockResolvedValue({})
    setup(makeReviewBoard())
    await userEvent.click(await screen.findByTestId('answer-20'))
    const panel = await screen.findByTestId('review-panel')
    expect(m.getStep).toHaveBeenCalledWith('test', '20', 1, '04-planner-questions')
    expect(await within(panel).findByText('Which format?')).toBeInTheDocument()
    expect(within(panel).getByTestId('review-instructions')).toHaveTextContent('Answer what you can.')
    expect(within(panel).getByTestId('review-github')).toHaveAttribute('href', expect.stringContaining('issuecomment-1'))
    const send = within(panel).getByTestId('review-send')
    expect(send).toBeDisabled()
    await userEvent.type(within(panel).getByTestId('answer-0'), 'ISO 8601')
    expect(send).toBeEnabled()
    await userEvent.click(send)
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 20, { answers: ['ISO 8601', '', ''], note: '' }))
    await waitFor(() => expect(screen.queryByTestId('review-panel')).not.toBeInTheDocument())
    expect(window.localStorage.getItem('mifal:review-draft:test:20/1/04-planner-questions')).toBeNull()
  })

  it('the card menu offers Answer… and Back to Triage', async () => {
    setup(makeReviewBoard())
    await userEvent.click(await screen.findByTestId('card-menu-20'))
    expect(await screen.findByTestId('action-answer')).toHaveTextContent('Answer…')
    expect(screen.getByTestId('action-back_to_triage')).toBeInTheDocument()
    expect(screen.queryByTestId('action-cancel_run')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('action-answer'))
    expect(await screen.findByTestId('review-panel')).toBeInTheDocument()
  })

  it('mobile board: Review chip and the Answer action work', async () => {
    setup(makeReviewBoard(), true)
    const chip = await screen.findByTestId('chip-review')
    expect(chip).toHaveTextContent('Review')
    expect(chip).toHaveTextContent('3')
    await userEvent.click(within(screen.getByTestId('card-20')).getByTestId('answer-20'))
    expect(await screen.findByTestId('review-panel')).toBeInTheDocument()
  })
})
