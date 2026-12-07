import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { IssueCardView } from '@/features/board/IssueCard'
import { BoardCtx, type BoardCtxValue } from '@/features/board/context'
import { card, column, run } from '@/features/board/fixtures'
import { api } from '@/lib/api/client'
import type { BriefState, GrillFinishResponse, StudioState } from '@/lib/api/types'
import demoFrameSource from './DemoFrame.tsx?raw'
import { DemoFrame } from './DemoFrame'
import DesignStudioPage, { budgetMeter } from './DesignStudioPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: {
    getDesign: vi.fn(), raiseDesignBudget: vi.fn(), closeReview: vi.fn(), listRepos: vi.fn(), getDesignBrief: vi.fn(),
    saveDesignBrief: vi.fn(), getIssue: vi.fn(), grillQuestions: vi.fn(), grillResearch: vi.fn(), grillFinish: vi.fn(),
  } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => <header data-testid="site-header" /> }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const state = (over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 2.5, remaining_usd: 7.5,
  paused: false, jobs: [], options: [], has_brief: false, ...over,
})
const noBrief: BriefState = { markdown: '', has_ui: true, comment_url: null, has_demos: false, updated_at: null }
const savedBrief = (over: Partial<BriefState> = {}): BriefState => ({
  ...noBrief, markdown: '# Design brief\n\n## Summary\n\nx\n', comment_url: 'https://github.com/a/b/issues/9#issuecomment-5', updated_at: 'now', ...over,
})

function Where() {
  return <span data-testid="where">{useLocation().pathname}</span>
}

function renderPage(path = '/r/test/design/9') {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/r/:repo/design/:issue" element={<DesignStudioPage />} />
          <Route path="/r/:repo" element={<Where />} />
          <Route path="*" element={<div data-testid="not-found" />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getDesignBrief.mockResolvedValue(noBrief)
  m.getIssue.mockResolvedValue({ number: 9, title: 'Saved searches', body: 'Let people save searches.' })
})

describe('DemoFrame', () => {
  it('is sandboxed with scripts only: no same-origin access, no referrer', () => {
    render(
      <MemoryRouter initialEntries={['/r/test']}>
        <Routes><Route path="/r/:repo" element={<DemoFrame number={9} option="a" version="v2" />} /></Routes>
      </MemoryRouter>,
    )
    const frame = screen.getByTestId('demo-frame')
    expect(frame).toHaveAttribute('sandbox', 'allow-scripts')
    expect(frame.getAttribute('sandbox')!.split(/\s+/)).toEqual(['allow-scripts'])
    expect(frame).toHaveAttribute('referrerpolicy', 'no-referrer')
    expect(frame).toHaveAttribute('src', '/api/repos/test/issues/9/design/demo/a/v2/index.html')
  })

  it('never names the same-origin token anywhere in its source', () => {
    expect(demoFrameSource).not.toContain('allow-same-origin')
  })
})

describe('budgetMeter', () => {
  it('turns warm near the cap and red when paused', () => {
    expect(budgetMeter({ budget_usd: 10, spent_usd: 2, paused: false })).toEqual({ share: 0.2, tone: 'ok' })
    expect(budgetMeter({ budget_usd: 10, spent_usd: 8, paused: false }).tone).toBe('warn')
    expect(budgetMeter({ budget_usd: 10, spent_usd: 10, paused: true })).toEqual({ share: 1, tone: 'fail' })
  })
})

describe('DesignStudioPage', () => {
  it('shows the stage, the live budget and an empty canvas', async () => {
    m.getDesign.mockResolvedValue(state())
    renderPage()
    await waitFor(() => expect(screen.getByTestId('design-stage')).toHaveTextContent('Stage: Design studio'))
    expect(screen.getByTestId('budget-text')).toHaveTextContent('$2.50 of $10.00')
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '2.5')
    expect(screen.getByTestId('design-canvas-empty')).toBeInTheDocument()
    expect(screen.queryByTestId('design-paused')).not.toBeInTheDocument()
    expect(m.getDesign).toHaveBeenCalledWith('test', 9)
  })

  it('renders the latest version of an option in the sandboxed frame', async () => {
    m.getDesign.mockResolvedValue(state({ options: [{ id: 'a', versions: ['v1', 'v2'] }] }))
    renderPage()
    const frame = await screen.findByTestId('demo-frame')
    expect(frame).toHaveAttribute('src', '/api/repos/test/issues/9/design/demo/a/v2/index.html')
    expect(frame).toHaveAttribute('sandbox', 'allow-scripts')
  })

  it('pauses at the cap and raises the budget from the studio', async () => {
    m.getDesign.mockResolvedValue(state({ spent_usd: 10, remaining_usd: 0, paused: true }))
    m.raiseDesignBudget.mockResolvedValue(state({ budget_usd: 25, spent_usd: 10, remaining_usd: 15 }))
    renderPage()
    expect(await screen.findByTestId('design-paused')).toHaveTextContent('paused')
    await userEvent.click(screen.getByTestId('raise-budget'))
    const input = await screen.findByTestId('budget-input')
    expect(input).toHaveValue(20)
    await userEvent.clear(input)
    await userEvent.type(input, '10')
    expect(screen.getByTestId('budget-confirm')).toBeDisabled() // only up
    await userEvent.clear(input)
    await userEvent.type(input, '25')
    await userEvent.click(screen.getByTestId('budget-confirm'))
    await waitFor(() => expect(m.raiseDesignBudget).toHaveBeenCalledWith('test', 9, 25))
    await waitFor(() => expect(screen.queryByTestId('design-paused')).not.toBeInTheDocument())
    expect(screen.getByTestId('budget-text')).toHaveTextContent('$10.00 of $25.00')
  })

  it('Close design ends the run and goes back to the board', async () => {
    m.getDesign.mockResolvedValue(state())
    m.closeReview.mockResolvedValue({})
    renderPage()
    await userEvent.click(await screen.findByTestId('close-design'))
    await userEvent.click(await screen.findByTestId('close-design-confirm'))
    await waitFor(() => expect(m.closeReview).toHaveBeenCalledWith('test', 9, expect.objectContaining({ note: expect.any(String) })))
    expect(await screen.findByTestId('where')).toHaveTextContent('/r/test')
  })

  it('a closed design has no Close or Raise buttons', async () => {
    m.getDesign.mockResolvedValue(state({ status: 'succeeded' }))
    renderPage()
    await waitFor(() => expect(screen.getByTestId('design-stage')).toHaveTextContent('Run succeeded'))
    expect(screen.queryByTestId('close-design')).not.toBeInTheDocument()
    expect(screen.queryByTestId('raise-budget')).not.toBeInTheDocument()
  })

  it('an issue without a design run is not found', async () => {
    const { HttpError } = await import('@/lib/api/client')
    m.getDesign.mockRejectedValue(new HttpError(404, 'no design run'))
    renderPage()
    expect(await screen.findByText(/not found|page/i)).toBeInTheDocument()
  })

  it('a failed load shows the error and a Retry that loads again', async () => {
    const { HttpError } = await import('@/lib/api/client')
    m.getDesign.mockRejectedValue(new HttpError(500, 'boom'))
    renderPage()
    const alert = await screen.findByTestId('design-error')
    expect(alert).toHaveTextContent('boom')
    expect(screen.getByTestId('design-stage')).toHaveTextContent('Could not load')
    const calls = m.getDesign.mock.calls.length
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(m.getDesign.mock.calls.length).toBeGreaterThan(calls))
  })
})

describe('the Design brief', () => {
  const FINISH: GrillFinishResponse = {
    summary: 'Decided.', suggestions: [], proposal_draft: null, proposal_graph: null,
    brief_markdown: '# Design brief\n\n## Summary\n\nA list.\n\n## UI\n\nHas UI: no\n',
    brief: {
      summary: 'A list.', goals: [], users: [], screens: [], data_shown: [], constraints: [], out_of_scope: [], open_questions: [],
      has_ui: false, has_ui_reason: 'Backend only.',
    },
  }

  it('starts with the grill when there is no brief, then makes the brief editable and approves it with the UI override', async () => {
    m.getDesign.mockResolvedValue(state())
    m.grillQuestions.mockResolvedValue({ questions: [{ id: 'q1', text: 'Who?', why: '', options: [{ id: 'o1', label: 'Members' }, { id: 'o2', label: 'Admins' }] }] })
    m.grillFinish.mockResolvedValue(FINISH)
    m.saveDesignBrief.mockImplementation(async (_r: string, _n: number, b: { markdown: string; has_ui: boolean }) => {
      const saved = savedBrief({ markdown: b.markdown, has_ui: b.has_ui })
      m.getDesignBrief.mockResolvedValue(saved) // the server keeps it: a refetch returns it
      return saved
    })
    const user = userEvent.setup()
    renderPage()
    expect(await screen.findByTestId('brief-start')).toBeInTheDocument()
    expect(screen.queryByTestId('brief-editor')).not.toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('brief-grill-start')).toBeEnabled())
    await user.click(screen.getByTestId('brief-grill-start'))
    await user.click(await screen.findByTestId('grill-start'))
    await user.click(await screen.findByTestId('grill-option-o1'))
    await user.click(screen.getByTestId('grill-next'))
    expect(await screen.findByTestId('brief-preview')).toHaveTextContent('No UI')
    expect(m.grillQuestions.mock.calls[0][1].context).toEqual({ kind: 'feature', feature: { title: 'Saved searches', body: 'Let people save searches.', number: 9 } })
    await user.click(screen.getByTestId('grill-approve'))
    const text = await screen.findByTestId('brief-text')
    expect(text).toHaveValue(FINISH.brief_markdown)
    expect(screen.getByTestId('brief-has-ui')).not.toBeChecked() // the planner's call
    expect(m.saveDesignBrief).not.toHaveBeenCalled() // nothing is posted until approved
    await user.click(screen.getByTestId('brief-has-ui')) // the override
    await user.click(screen.getByTestId('brief-approve'))
    await waitFor(() => expect(m.saveDesignBrief).toHaveBeenCalledWith('test', 9, { markdown: FINISH.brief_markdown, has_ui: true }))
    expect(await screen.findByTestId('brief-comment')).toHaveAttribute('href', 'https://github.com/a/b/issues/9#issuecomment-5')
    expect(screen.getByTestId('brief-saved')).toBeInTheDocument()
  })

  it('shows a saved brief, edits it, and tells that demos make the edit a change request', async () => {
    m.getDesign.mockResolvedValue(state({ has_brief: true, options: [{ id: 'a', versions: ['v1'] }] }))
    m.getDesignBrief.mockResolvedValue(savedBrief({ has_demos: true }))
    m.saveDesignBrief.mockImplementation(async (_r: string, _n: number, b: { markdown: string; has_ui: boolean }) => savedBrief({ markdown: b.markdown }))
    const user = userEvent.setup()
    renderPage()
    const text = await screen.findByTestId('brief-text')
    expect(screen.queryByTestId('brief-start')).not.toBeInTheDocument()
    expect(screen.getByTestId('brief-approve')).toBeDisabled() // nothing changed
    expect(screen.queryByTestId('brief-change-note')).not.toBeInTheDocument()
    await user.type(text, ' more')
    expect(screen.getByTestId('brief-change-note')).toHaveTextContent('change request')
    await user.click(screen.getByTestId('brief-approve'))
    await waitFor(() => expect(m.saveDesignBrief).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.getByTestId('brief-approve')).toBeDisabled())
  })

  it('shows a save error and keeps the edits', async () => {
    const { HttpError } = await import('@/lib/api/client')
    m.getDesign.mockResolvedValue(state({ has_brief: true }))
    m.getDesignBrief.mockResolvedValue(savedBrief())
    m.saveDesignBrief.mockRejectedValue(new HttpError(422, 'the brief is missing the sections: Goals'))
    const user = userEvent.setup()
    renderPage()
    const text = await screen.findByTestId('brief-text')
    await user.type(text, 'x')
    await user.click(screen.getByTestId('brief-approve'))
    expect(await screen.findByTestId('brief-save-error')).toHaveTextContent('missing the sections')
    expect(screen.getByTestId('brief-text')).toHaveValue(savedBrief().markdown + 'x')
  })

  it('a closed design shows the brief read-only', async () => {
    m.getDesign.mockResolvedValue(state({ status: 'succeeded', has_brief: true }))
    m.getDesignBrief.mockResolvedValue(savedBrief())
    renderPage()
    expect(await screen.findByTestId('brief-text')).toHaveAttribute('readonly')
    expect(screen.getByTestId('brief-approve')).toBeDisabled()
  })

  it('shows a load error with a Retry', async () => {
    m.getDesign.mockResolvedValue(state())
    m.getDesignBrief.mockRejectedValue(new Error('nope'))
    renderPage()
    expect(await screen.findByTestId('brief-error')).toHaveTextContent('nope')
  })
})

describe('the board card of a design run', () => {
  function renderCard(kind: 'studio' | 'questions') {
    const ctx = {
      workflow: 'design', columns: new Map(), actions: {}, openCard: vi.fn(), openRun: vi.fn(), openReview: vi.fn(),
      confirm: vi.fn(), dnd: false, runAction: vi.fn(),
    } as unknown as BoardCtxValue
    const c = card(9, 'review', {
      run: run({
        ticket: '9', status: 'waiting', current: [],
        review: { step_id: '02-design-studio', node_name: 'Design studio', kind, since: null, questions: 0, answered: false, comment_url: null },
      }),
    })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider>
          <MemoryRouter initialEntries={['/r/test/w/design']}>
            <Routes>
              <Route path="/r/:repo/w/:workflow" element={
                <BoardCtx.Provider value={ctx}><IssueCardView card={c} column={column('review', 'Review', 'review', 'review')} /></BoardCtx.Provider>
              } />
            </Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    )
  }

  it('links a studio card to the studio instead of the answer panel', () => {
    renderCard('studio')
    expect(screen.getByTestId('studio-9')).toHaveAttribute('href', '/r/test/design/9')
    expect(screen.queryByTestId('answer-9')).not.toBeInTheDocument()
  })

  it('leaves other review cards alone', () => {
    renderCard('questions')
    expect(screen.getByTestId('answer-9')).toBeInTheDocument()
    expect(screen.queryByTestId('studio-9')).not.toBeInTheDocument()
  })
})
