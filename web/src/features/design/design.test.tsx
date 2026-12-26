import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { IssueCardView } from '@/features/board/IssueCard'
import { BoardCtx, type BoardCtxValue } from '@/features/board/context'
import { card, column, run } from '@/features/board/fixtures'
import { api } from '@/lib/api/client'
import type { BriefState, StudioState } from '@/lib/api/types'
import demoFrameSource from './DemoFrame.tsx?raw'
import { DemoFrame } from './DemoFrame'
import DesignStudioPage, { budgetMeter } from './DesignStudioPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: {
    getDesignOption: vi.fn(), buildDesignOption: vi.fn(), applyDesignChanges: vi.fn(), restoreDesignVersion: vi.fn(), listPins: vi.fn(),
    addPin: vi.fn(), patchPin: vi.fn(), getDesignChat: vi.fn(), sendDesignChat: vi.fn(), grillFinish: vi.fn(), getBrief: vi.fn(), saveBrief: vi.fn(), approveBrief: vi.fn(), getDesign: vi.fn(), raiseDesignBudget: vi.fn(), closeReview: vi.fn(), listRepos: vi.fn(),
    getOptionsPlan: vi.fn(), proposeDirections: vi.fn(), startOptions: vi.fn(), rebuildOptions: vi.fn(), pickOption: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => <header data-testid="site-header" /> }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const state = (over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 2.5, remaining_usd: 7.5,
  paused: false, jobs: [], options: [], ...over,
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
  window.sessionStorage.clear()
  m.getOptionsPlan.mockResolvedValue({ rounds: [], current: 0, picked: null, brief_changed: false, build_cap_usd: 5 })
})

describe('DemoFrame', () => {
  it('is sandboxed with scripts only: no same-origin access, no referrer', () => {
    render(
      <MemoryRouter initialEntries={['/r/test']}>
        <Routes><Route path="/r/:repo" element={<DemoFrame number={9} option="a" version="v2" />} /></Routes>
      </MemoryRouter>,
    )
    const frame = screen.getByTestId('demo-frame')
    expect(frame).toHaveAttribute('sandbox', 'allow-scripts allow-forms')
    expect(frame.getAttribute('sandbox')!.split(/\s+/)).toEqual(['allow-scripts', 'allow-forms'])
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
    renderPage('/r/test/design/9?step=options')
    await waitFor(() => expect(screen.getByTestId('design-stage')).toHaveTextContent('Stage: Design studio'))
    expect(screen.getByTestId('budget-text')).toHaveTextContent('$2.50 of $10.00')
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '2.5')
    expect(await screen.findByTestId('options-setup')).toBeInTheDocument()
    expect(screen.queryByTestId('design-paused')).not.toBeInTheDocument()
    expect(m.getDesign).toHaveBeenCalledWith('test', 9)
  })

  it('renders the latest version of an option in the sandboxed frame', async () => {
    m.getDesign.mockResolvedValue(state({ options: [{ id: 'a', versions: ['v1', 'v2'] }] }))
    renderPage('/r/test/design/9?step=options')
    const frame = await screen.findByTestId('demo-frame')
    expect(frame).toHaveAttribute('src', '/api/repos/test/issues/9/design/demo/a/v2/index.html')
    expect(frame).toHaveAttribute('sandbox', 'allow-scripts allow-forms')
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

describe('BriefPanel', () => {
  const brief = (over: Partial<BriefState> = {}): BriefState => ({
    markdown: '# T\n<!-- has-ui: true -->\n\n## Goals\n- a\n', has_ui: true, approved: false, comment_url: null, demos_exist: false, ...over,
  })

  it('edits, overrides has-UI and approves with the edited text', async () => {
    m.getDesign.mockResolvedValue(state())
    m.getBrief.mockResolvedValue(brief())
    const approvedBrief = brief({ approved: true, has_ui: false, comment_url: 'https://github.com/o/r/issues/9#issuecomment-1' })
    m.approveBrief.mockImplementation(() => { m.getBrief.mockResolvedValue(approvedBrief); return Promise.resolve(approvedBrief) }) // a refetch (the canvas mounts for a brief with no UI) must see the approval
    renderPage('/r/test/design/9?step=brief')
    const text = await screen.findByTestId('brief-text')
    await userEvent.type(text, 'more')
    await userEvent.click(screen.getByTestId('brief-has-ui'))
    await userEvent.click(screen.getByTestId('brief-approve'))
    await waitFor(() => expect(m.approveBrief).toHaveBeenCalled())
    expect(m.approveBrief.mock.calls[0][2]).toEqual({ markdown: expect.stringContaining('more'), has_ui: false })
    expect(await screen.findByTestId('brief-comment-link')).toHaveAttribute('href', expect.stringContaining('issuecomment-1'))
  })

  it('offers the grill when there is no brief yet', async () => {
    m.getDesign.mockResolvedValue(state())
    m.getBrief.mockResolvedValue(brief({ markdown: '' }))
    renderPage()
    expect(await screen.findByTestId('brief-start')).toBeInTheDocument()
    expect(screen.getByTestId('start-go')).toBeDisabled()
    expect(screen.getByTestId('start-hint')).toHaveTextContent('Describe the idea to start.')
  })

  it('Skip questions writes the brief without answers and leaves every open question to the designer', async () => {
    m.getDesign.mockResolvedValue(state({ title: 'Saved searches' }))
    m.getBrief.mockResolvedValue(brief({ markdown: '', approved: false }))
    m.grillFinish.mockResolvedValue({
      summary: '', suggestions: [], proposal_draft: null, proposal_graph: null,
      brief: { title: 'Saved searches', goals: ['Find fast'], users: [], screens: [], data_shown: [], constraints: [], out_of_scope: [], open_questions: ['Who may edit?', 'How long?'], has_ui: true },
    })
    m.saveBrief.mockResolvedValue(brief({ markdown: 'x', approved: false }))
    const user = userEvent.setup()
    renderPage()
    expect(await screen.findByTestId('grill-full')).toHaveAttribute('aria-pressed', 'true')
    await user.type(screen.getByTestId('brief-description'), 'Save a board filter')
    await user.click(screen.getByTestId('grill-skip'))
    expect(screen.getByTestId('grill-skip')).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByTestId('count-3'))
    expect(screen.getByTestId('count-3')).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByTestId('start-go'))
    await waitFor(() => expect(m.saveBrief).toHaveBeenCalled())
    expect(m.grillFinish.mock.calls[0][1].answers).toEqual([])
    const saved = m.saveBrief.mock.calls[0][2].markdown as string
    expect(saved).toContain('## Answers\n- Who may edit? → Designer decides\n- How long? → Designer decides\n')
    expect(window.sessionStorage.getItem('mifal.design.count.9')).toBe('3')
  })

  it('shows a draft brief with its Draft badge, Approve brief and the questions beside it', async () => {
    m.getDesign.mockResolvedValue(state())
    m.getBrief.mockResolvedValue(brief({ approved: false, markdown: '# T\n\n## Open questions\n- Who?\n' }))
    renderPage()
    expect(await screen.findByTestId('brief-draft')).toHaveTextContent('Draft')
    expect(screen.getByTestId('brief-next')).toHaveTextContent('1 question is open')
    expect(screen.getByTestId('brief-approve')).toHaveTextContent('Approve brief')
    expect(screen.getByTestId('open-questions')).toBeInTheDocument()
  })

  it('offers Undo edit and Approve again once an approved brief is edited', async () => {
    m.getDesign.mockResolvedValue(state())
    m.getBrief.mockResolvedValue(brief({ approved: true }))
    const user = userEvent.setup()
    renderPage('/r/test/design/9?step=brief')
    await user.type(await screen.findByTestId('brief-text'), 'more')
    expect(screen.getByTestId('brief-changed')).toHaveTextContent('Edited after approval')
    expect(screen.getByTestId('brief-approve')).toHaveTextContent('Approve again')
    await user.click(screen.getByTestId('brief-undo'))
    expect(screen.getByTestId('brief-approved')).toBeInTheDocument()
  })

  it('prefills "What should it do?" from the issue body and keeps an emptied box empty', async () => {
    m.getDesign.mockResolvedValue(state({ title: 'Safety net', body: 'Out of scope: coverage pages' }))
    m.getBrief.mockResolvedValue(brief({ markdown: '' }))
    renderPage()
    const box = (await screen.findByTestId('brief-description')) as HTMLTextAreaElement
    await waitFor(() => expect(box.value).toBe('Out of scope: coverage pages'))
    expect(screen.queryByTestId('brief-cut')).not.toBeInTheDocument()
    await userEvent.clear(box)
    expect(box.value).toBe('') // the server still gets the ticket as its own section
  })

  it('says that a body over 20,000 characters is cut', async () => {
    m.getDesign.mockResolvedValue(state({ title: 'Safety net', body: 'x'.repeat(25000) }))
    m.getBrief.mockResolvedValue(brief({ markdown: '' }))
    renderPage()
    expect(await screen.findByTestId('brief-cut')).toHaveTextContent('Cut to the first 20,000 characters of 25,000')
  })

  it('shows a failed approve in an alert and keeps Approve available for a retry', async () => {
    m.getDesign.mockResolvedValue(state())
    m.getBrief.mockResolvedValue(brief())
    m.approveBrief.mockRejectedValue(new Error('GitHub is down'))
    renderPage()
    await userEvent.click(await screen.findByTestId('brief-approve'))
    expect(await screen.findByTestId('brief-error-line')).toHaveTextContent('GitHub is down')
    expect(screen.getByTestId('brief-approve')).toBeEnabled()
  })

  it('shows a failed brief load with a Retry that loads again', async () => {
    m.getDesign.mockResolvedValue(state())
    m.getBrief.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(brief())
    renderPage('/r/test/design/9?step=brief')
    expect(await screen.findByTestId('brief-error')).toHaveTextContent('boom')
    await userEvent.click(within(screen.getByTestId('brief-error')).getByRole('button', { name: 'Retry' }))
    expect(await screen.findByTestId('brief-text')).toBeInTheDocument()
  })

  it('keeps the has-UI marker line in the text in step with the checkbox, and Grill again asks for the feature first', async () => {
    m.getDesign.mockResolvedValue(state({ title: 'Saved searches' }))
    m.getBrief.mockResolvedValue(brief())
    renderPage()
    await userEvent.click(await screen.findByTestId('brief-has-ui'))
    expect((screen.getByTestId('brief-text') as HTMLTextAreaElement).value).toContain('<!-- has-ui: false -->')
    await userEvent.click(screen.getByTestId('brief-regrill'))
    expect(screen.getByTestId('brief-title')).toHaveValue('T')
    expect((screen.getByTestId('brief-description') as HTMLTextAreaElement).value).toContain('## Goals')
  })
})
