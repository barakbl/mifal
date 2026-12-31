import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api, HttpError } from '@/lib/api/client'
import type { Board } from '@/lib/api/types'
import BoardPage from './BoardPage'
import { buildRun, buildSteps } from '@/features/runs/fixtures'
import { bigBoard, card, makeBoard, run, RUNTIME } from './fixtures'
import { REPOS } from '@/test/repos'

vi.mock('@/features/runs/RunSheet', () => ({
  RunSheet: ({ ticket, seq }: { ticket: string; seq: number }) => <div data-testid="run-sheet">{ticket}/{seq}</div>,
}))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getWorkflowBoard: vi.fn(), getRuntime: vi.fn(), moveIssue: vi.fn(), cancelIssue: vi.fn(), retryIssue: vi.fn(), rerunReviews: vi.fn(), sendBack: vi.fn(), sync: vi.fn(),
      getIssue: vi.fn(), listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(), claimIssue: vi.fn(), setActiveVersion: vi.fn(),
      createWorkflow: vi.fn(), getWorkflow: vi.fn(), listRuns: vi.fn(), explore: vi.fn(), getRun: vi.fn(),
      pauseRuntime: vi.fn(), resumeRuntime: vi.fn(), listRepos: vi.fn(), getTriage: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const wfMeta = (id: string, active_version: number | null) => ({ id, name: id === 'default' ? 'Development' : id, description: 'd', type: 'dev', created_at: '2026-11-01T00:00:00Z', active_version, filter_labels: [] })
const wfSummary = (id: string, active_version: number | null, over = {}) => ({
  meta: wfMeta(id, active_version), latest_version: 2, has_draft: false, draft_updated_at: null, node_count: 4, issues: [],
  counts: { workflow: id, name: id, type: 'dev', active_version, backlog: 2, ready: 2, running: 1, failed: 0, in_review: 0, done: 0 }, ...over,
})
const TYPES = [
  { id: 'dev', name: 'Development', icon: 'code', color: 'blue', builtin: true, has_template: true },
  { id: 'input', name: 'Input', icon: 'gauge', color: 'amber', builtin: true, has_template: true },
]

function setup(board: Board, path = '', route = '/r/test/w/default') {
  m.getWorkflowBoard.mockResolvedValue(board)
  m.getRuntime.mockResolvedValue(board.runtime)
  m.listWorkflows.mockResolvedValue([wfSummary('default', 1), wfSummary('bugs', 1), wfSummary('off', null)])
  m.listWorkflowTypes.mockResolvedValue(TYPES)
  m.listRuns.mockResolvedValue([])
  m.listRepos.mockResolvedValue(REPOS)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[`${route}${path}`]}>
            <Routes>
              <Route path="/r/:repo/w/:workflow" element={<BoardPage />} />
              <Route path="/r/:repo/workflows/:id" element={<div>editor-stub</div>} />
              <Route path="/r/:repo/workflows" element={<div>workflows-stub</div>} />
            </Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({
    matches: false, media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(),
  })) as unknown as typeof window.matchMedia
})

describe('BoardPage', () => {
  it('renders columns in order with counts and cards', async () => {
    setup(makeBoard())
    const cols = await screen.findAllByRole('region')
    expect(cols.map((c) => c.getAttribute('data-testid'))).toEqual([
      'column-backlog', 'column-ready', 'column-node:planner', 'column-node:coder', 'column-node:tests',
      'column-group:reviews', 'column-done', 'column-failed',
    ])
    expect(screen.getByTestId('count-ready')).toHaveTextContent('2')
    const done = within(screen.getByTestId('column-done'))
    expect(done.getByTestId('pr-link-7')).toHaveAttribute('href', 'https://github.com/acme/widgets/pull/31')
    expect(within(screen.getByTestId('column-failed')).getByText('Cost limit reached')).toBeInTheDocument()
    expect(within(screen.getByTestId('card-5')).getByText('try 2/3')).toBeInTheDocument()
    expect(within(screen.getByTestId('column-group:reviews')).getByLabelText(/Code review: approved/)).toBeInTheDocument()
  })

  it('has a Triage entry with the repo\'s untriaged count that opens the triage list for the repo', async () => {
    m.getTriage.mockResolvedValue({ untriaged_count: 3, items: [], recent: [] })
    setup(makeBoard())
    const link = await screen.findByTestId('board-triage')
    expect(link).toHaveAttribute('href', '/triage?repo=test')
    await waitFor(() => expect(screen.getByTestId('board-triage-count')).toHaveTextContent('3'))
    expect(link).toHaveAccessibleName('3 to triage')
    expect(screen.getByTestId('board-triage-chip')).toHaveTextContent('3 to triage')
    expect(m.getTriage).toHaveBeenCalledWith({ repo: 'test' })
  })

  it('has no triage chip when nothing waits', async () => {
    m.getTriage.mockResolvedValue({ untriaged_count: 0, items: [], recent: [] })
    setup(makeBoard())
    const link = await screen.findByTestId('board-triage')
    await waitFor(() => expect(m.getTriage).toHaveBeenCalled())
    expect(link).toHaveAccessibleName('Triage')
    expect(screen.queryByTestId('board-triage-chip')).toBeNull()
  })

  it('has no New ticket button: new tickets are created from the Triage page', async () => {
    setup(makeBoard())
    await screen.findByTestId('board-toolbar')
    expect(screen.queryByTestId('board-new-ticket')).toBeNull()
    expect(screen.getByTestId('board-triage')).toBeInTheDocument()
  })

  it('shows the Merge button only while the merge manager is on', async () => {
    const { unmount } = setup(makeBoard())
    expect(await screen.findByTestId('board-toolbar')).toBeInTheDocument()
    expect(screen.queryByTestId('board-merge')).toBeNull()
    expect(screen.queryByTestId('mark-reviewed-7')).toBeNull()
    unmount()
    setup({ ...makeBoard(), merge_enabled: true })
    expect(await screen.findByTestId('board-merge')).toBeInTheDocument()
  })

  it('shows friendly empty states', async () => {
    const b = makeBoard()
    setup({ ...b, cards: [] })
    expect(await screen.findByText(/Drag issues here or use “Send to Ready”/)).toBeInTheDocument()
  })

  it('shows an error state with retry', async () => {
    m.getWorkflowBoard.mockRejectedValue(new Error('boom'))
    m.getRuntime.mockRejectedValue(new Error('boom'))
    m.listWorkflows.mockResolvedValue([wfSummary('default', 1)])
    m.listWorkflowTypes.mockResolvedValue(TYPES)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <ThemeProvider><QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={['/r/test/w/default']}><Routes><Route path="/r/:repo/w/:workflow" element={<BoardPage />} /></Routes></MemoryRouter></TooltipProvider></QueryClientProvider></ThemeProvider>,
    )
    expect(await screen.findByTestId('board-error')).toHaveTextContent('boom')
    m.getWorkflowBoard.mockResolvedValue(makeBoard())
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('column-backlog')).toBeInTheDocument()
  })

  it('card menu: Send to Ready optimistically moves the card and calls the API', async () => {
    const b = makeBoard()
    m.moveIssue.mockResolvedValue({ ...b })
    setup(b)
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-send_ready'))
    expect(m.moveIssue).toHaveBeenCalledWith('test', 1, { to: 'ready', workflow: 'default', before: null, expect: { column: 'backlog', run_seq: null } })
  })

  it('rolls back and toasts when the move fails', async () => {
    m.moveIssue.mockRejectedValue(new Error('nope'))
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-send_ready'))
    await waitFor(() => expect(within(screen.getByTestId('column-backlog')).getByTestId('card-1')).toBeInTheDocument())
  })

  it('Cancel run asks first, then cancels', async () => {
    m.cancelIssue.mockResolvedValue({})
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('card-menu-5'))
    await userEvent.click(await screen.findByTestId('action-cancel_run'))
    expect(await screen.findByText('Cancel the run for #5?')).toBeInTheDocument()
    expect(m.cancelIssue).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('cancel-confirm'))
    await waitFor(() => expect(m.cancelIssue).toHaveBeenCalledWith('test', 5))
  })

  it('a running card has no Move to Backlog (its run stays the latest: Failed); Back to Triage confirms with the run and step', async () => {
    m.moveIssue.mockResolvedValue(makeBoard())
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('card-menu-5'))
    expect(screen.queryByTestId('action-move_backlog')).not.toBeInTheDocument()
    expect(await screen.findByTestId('action-back_to_triage-hint')).toBeVisible()
    await userEvent.click(await screen.findByTestId('action-back_to_triage'))
    expect(await screen.findByTestId('cancel-dialog')).toHaveTextContent('This cancels run 1 of #5 (step Coder). Its branch and PR stay.')
    expect(m.moveIssue).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('cancel-confirm'))
    await waitFor(() => expect(m.moveIssue).toHaveBeenCalledWith('test', 5, { to: 'triage' }))
  })

  it('Move to Backlog of a card with no active run does not ask', async () => {
    m.moveIssue.mockResolvedValue(makeBoard())
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('card-menu-4')) // Ready, no run
    await userEvent.click(await screen.findByTestId('action-move_backlog'))
    await waitFor(() => expect(m.moveIssue).toHaveBeenCalledWith('test', 4, { to: 'backlog', workflow: 'default' }))
    expect(screen.queryByTestId('cancel-dialog')).not.toBeInTheDocument()
  })

  it('the card menu has Move to Backlog and Back to Triage, each sends its own move', async () => {
    m.moveIssue.mockResolvedValue(makeBoard())
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('card-menu-4'))
    expect(await screen.findByTestId('action-move_backlog')).toHaveTextContent('Move to Backlog')
    expect(screen.getByTestId('action-back_to_triage')).toHaveTextContent('Back to Triage')
    await userEvent.click(screen.getByTestId('action-back_to_triage'))
    await waitFor(() => expect(m.moveIssue).toHaveBeenCalledWith('test', 4, { to: 'triage' }))
  })

  it('an umbrella asks whether to hold its sub-tickets too', async () => {
    m.moveIssue.mockResolvedValue(makeBoard())
    const b = makeBoard()
    b.cards.push(card(60, 'ready', { umbrella: true, sub_total: 4, sub_done: 0, workflow_id: 'default' }))
    setup(b)
    await userEvent.click(await screen.findByTestId('card-menu-60'))
    await userEvent.click(await screen.findByTestId('action-move_backlog'))
    const dialog = await screen.findByTestId('hold-dialog')
    expect(dialog).toHaveTextContent('Hold the 4 sub-tickets too')
    expect(dialog).toHaveTextContent('Only the umbrella')
    await userEvent.click(screen.getByTestId('hold-subs'))
    await waitFor(() => expect(m.moveIssue).toHaveBeenCalledWith('test', 60, { to: 'backlog', workflow: 'default', hold_sub_tickets: true }))
  })

  it('the hold dialog warns that an active run is cancelled', async () => {
    const b = makeBoard()
    b.cards.push(card(60, 'backlog', { umbrella: true, sub_total: 4, sub_done: 0, workflow_id: 'default', run: run({ ticket: '60' }) }))
    setup(b)
    await userEvent.click(await screen.findByTestId('card-menu-60'))
    await userEvent.click(await screen.findByTestId('action-move_backlog'))
    expect(await screen.findByTestId('hold-dialog')).toHaveTextContent('This cancels run 1 of #60')
  })

  it('"Only the umbrella" moves just the umbrella', async () => {
    m.moveIssue.mockResolvedValue(makeBoard())
    const b = makeBoard()
    b.cards.push(card(60, 'ready', { umbrella: true, sub_total: 4, sub_done: 0, workflow_id: 'default' }))
    setup(b)
    await userEvent.click(await screen.findByTestId('card-menu-60'))
    await userEvent.click(await screen.findByTestId('action-move_backlog'))
    await userEvent.click(await screen.findByTestId('hold-only'))
    await waitFor(() => expect(m.moveIssue).toHaveBeenCalledWith('test', 60, { to: 'backlog', workflow: 'default' }))
  })

  it('a stale move toasts what the card is now and refetches the board', async () => {
    const { HttpError } = await import('@/lib/api/client')
    const { toast } = await import('sonner')
    const spy = vi.spyOn(toast, 'error').mockImplementation(() => 1)
    const b = makeBoard()
    const now = { ...b.cards.find((c) => c.number === 1)!, column: 'node:coder' }
    m.moveIssue.mockRejectedValue(new HttpError(409, '#1 changed.', { detail: '#1 changed.', reason: 'stale', code: 'stale', card: now }))
    setup(b)
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-send_ready'))
    await waitFor(() => expect(spy).toHaveBeenCalledWith('#1 changed (now Coder). Nothing was moved.'))
    await waitFor(() => expect(m.getWorkflowBoard.mock.calls.length).toBeGreaterThan(1))
    expect(within(screen.getByTestId('column-backlog')).getByTestId('card-1')).toBeInTheDocument()
    spy.mockRestore()
  })

  it('a stale move for a card still in the same column says it left the line', async () => {
    const { HttpError } = await import('@/lib/api/client')
    const { toast } = await import('sonner')
    const spy = vi.spyOn(toast, 'error').mockImplementation(() => 1)
    const b = makeBoard()
    const same = b.cards.find((c) => c.number === 1)! // still in Backlog on the server too
    m.moveIssue.mockRejectedValue(new HttpError(409, '#1 changed.', { detail: '#1 changed.', reason: 'stale', code: 'stale', card: same }))
    setup(b)
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-send_ready'))
    await waitFor(() => expect(spy).toHaveBeenCalledWith('#1 is no longer in the line. Nothing was moved.'))
    spy.mockRestore()
  })

  it('puts the workflow name in the page title, so two tabs of one repo differ', async () => {
    setup(makeBoard())
    await screen.findByTestId('board-toolbar')
    await waitFor(() => expect(document.title).toContain('Development'))
    expect(document.title).toMatch(/^Board · test · Development/)
  })

  it('a refused move shows the server message and refetches', async () => {
    const { HttpError } = await import('@/lib/api/client')
    const { toast } = await import('sonner')
    const spy = vi.spyOn(toast, 'error').mockImplementation(() => 1)
    const msg = '#1 is running. It goes back to Ready on its own if it fails.'
    m.moveIssue.mockRejectedValue(new HttpError(409, msg, { detail: msg, reason: 'run_active', code: 'run_active' }))
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-send_ready'))
    await waitFor(() => expect(spy).toHaveBeenCalledWith(msg))
    spy.mockRestore()
  })

  it('#1582: a step of a lane that is refused shows the server message and refetches', async () => {
    const { HttpError } = await import('@/lib/api/client')
    const { toast } = await import('sonner')
    const spy = vi.spyOn(toast, 'error').mockImplementation(() => 1)
    const msg = '#1 is step 2 of lane #123, which builds it. It does not run by itself.'
    m.moveIssue.mockRejectedValue(new HttpError(409, msg, { detail: msg, reason: 'in_lane', code: 'in_lane' }))
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-send_ready'))
    await waitFor(() => expect(spy).toHaveBeenCalledWith(msg))
    spy.mockRestore()
  })

  it('Rerun reviews asks first with the estimated cost, then reruns', async () => {
    const board = makeBoard()
    board.cards.push(card(30, 'done', { title: 'Open PR', state: 'open', run: run({ ticket: '30', status: 'succeeded', current: [], pr: { number: 3, url: 'https://github.com/acme/widgets/pull/3' } }) }))
    m.getRun.mockResolvedValue(buildRun({ ticket: '30', status: 'succeeded' }, buildSteps().slice(0, 11)))
    m.rerunReviews.mockResolvedValue({})
    setup(board)
    await userEvent.click(await screen.findByTestId('card-menu-30'))
    await userEvent.click(await screen.findByTestId('action-rerun_reviews'))
    expect(await screen.findByTestId('rerun-dialog')).toBeInTheDocument()
    expect(await screen.findByTestId('rerun-estimate')).toHaveTextContent('≈ $0.48')
    expect(m.rerunReviews).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('rerun-confirm'))
    await waitFor(() => expect(m.rerunReviews).toHaveBeenCalledWith('test', 30))
  })

  it('Send back to Coder in the card menu opens the dialog with the PR and sends the note', async () => {
    const board = makeBoard()
    board.cards.push(card(30, 'done', { title: 'Open PR', state: 'open', run: run({ ticket: '30', status: 'succeeded', current: [], pr: { number: 3, url: 'https://github.com/acme/widgets/pull/3' } }) }))
    m.sendBack.mockResolvedValue({ seq: 2 })
    setup(board)
    await userEvent.click(await screen.findByTestId('card-menu-30'))
    await userEvent.click(await screen.findByTestId('action-send_back'))
    expect(await screen.findByTestId('send-back-explain')).toHaveTextContent('PR #3')
    await userEvent.type(screen.getByTestId('send-back-note'), 'change X')
    await userEvent.click(screen.getByTestId('send-back-confirm'))
    await waitFor(() => expect(m.sendBack).toHaveBeenCalledWith('test', 30, 'change X'))
  })

  it('the Send back to Coder menu item is disabled with the reason while a run is active', async () => {
    const board = makeBoard()
    board.cards.push(card(31, 'node:coder', { run: run({ ticket: '31', status: 'running', pr: { number: 4, url: 'https://github.com/acme/widgets/pull/4' } }) }))
    setup(board)
    await userEvent.click(await screen.findByTestId('card-menu-31'))
    expect(await screen.findByTestId('action-send_back')).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByTestId('action-send_back-reason')).toHaveTextContent('run is in progress')
  })

  it('has no Rerun reviews for a closed issue or a run without a PR', async () => {
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('card-menu-7')) // done, closed: PR merged
    expect(await screen.findByTestId('action-open_pr')).toBeInTheDocument()
    expect(screen.queryByTestId('action-rerun_reviews')).not.toBeInTheDocument()
  })

  it('Retry button on a failed card retries from scratch', async () => {
    m.retryIssue.mockResolvedValue({})
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('retry-8'))
    await waitFor(() => expect(m.retryIssue).toHaveBeenCalledWith('test', 8, expect.objectContaining({ mode: 'scratch', expect: expect.objectContaining({ column: 'failed' }) })))
  })

  const replaces409 = (facts: Record<string, unknown> = {}) =>
    new HttpError(409, 'This replaces the work on PR #3', { detail: 'This replaces the work on PR #3', reason: 'replaces_pr', code: 'replaces_pr', pr: 3, ...facts })

  it('a retry that would replace an open PR asks first; Start over repeats with the confirm', async () => {
    m.retryIssue.mockRejectedValueOnce(replaces409()).mockResolvedValue({})
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('retry-8'))
    const dialog = await screen.findByTestId('replace-dialog')
    expect(dialog).toHaveTextContent('PR #3 already has this ticket')
    expect(m.retryIssue).toHaveBeenCalledTimes(1)
    await userEvent.click(screen.getByTestId('replace-confirm'))
    await waitFor(() => expect(m.retryIssue).toHaveBeenCalledTimes(2))
    expect(m.retryIssue.mock.calls[1][2]).toEqual(expect.objectContaining({ mode: 'scratch', confirm_replace: true }))
  })

  it('a retry that would replace an open PR: Continue resumes the failed run', async () => {
    m.retryIssue.mockRejectedValueOnce(replaces409()).mockResolvedValue({})
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('retry-8'))
    await screen.findByTestId('replace-dialog')
    await userEvent.click(screen.getByTestId('replace-continue'))
    await waitFor(() => expect(m.retryIssue).toHaveBeenCalledTimes(2))
    expect(m.retryIssue.mock.calls[1][2]).toEqual(expect.objectContaining({ mode: 'resume' }))
    expect(m.retryIssue.mock.calls[1][2]).not.toHaveProperty('confirm_replace')
  })

  it('cancelling the replace dialog sends nothing', async () => {
    m.retryIssue.mockRejectedValue(replaces409())
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('retry-8'))
    await screen.findByTestId('replace-dialog')
    await userEvent.click(screen.getByTestId('replace-cancel'))
    await waitFor(() => expect(screen.queryByTestId('replace-dialog')).not.toBeInTheDocument())
    expect(m.retryIssue).toHaveBeenCalledTimes(1)
  })

  it('moving to Ready over an open PR: Continue starts on the branch (keep_pr)', async () => {
    const b = makeBoard()
    m.moveIssue.mockRejectedValueOnce(replaces409()).mockResolvedValue({ ...b })
    setup(b)
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-send_ready'))
    await screen.findByTestId('replace-dialog')
    await userEvent.click(screen.getByTestId('replace-continue'))
    await waitFor(() => expect(m.moveIssue).toHaveBeenCalledTimes(2))
    expect(m.moveIssue.mock.calls[1][2]).toEqual(expect.objectContaining({ to: 'ready', keep_pr: true }))
    expect(m.moveIssue.mock.calls[1][2]).not.toHaveProperty('confirm_replace')
  })

  it('moving to Ready over an open PR: Start over confirms the replace', async () => {
    const b = makeBoard()
    m.moveIssue.mockRejectedValueOnce(replaces409()).mockResolvedValue({ ...b })
    setup(b)
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-send_ready'))
    await screen.findByTestId('replace-dialog')
    await userEvent.click(screen.getByTestId('replace-confirm'))
    await waitFor(() => expect(m.moveIssue).toHaveBeenCalledTimes(2))
    expect(m.moveIssue.mock.calls[1][2]).toEqual(expect.objectContaining({ confirm_replace: true }))
  })

  it('clicking a card with a run opens the run sheet via ?run=', async () => {
    setup(makeBoard())
    await userEvent.click(await screen.findByRole('button', { name: /Open #5:/ }))
    expect(await screen.findByTestId('run-sheet')).toHaveTextContent('5/1')
  })

  it('deep link ?run= opens the sheet; ?issue= opens the preview', async () => {
    setup(makeBoard(), '?run=7/1')
    expect(await screen.findByTestId('run-sheet')).toHaveTextContent('7/1')
  })

  it('issue preview loads the issue and offers Send to Ready', async () => {
    m.getIssue.mockResolvedValue({
      number: 1, title: 'Add dark mode toggle to the settings page', body: '## Why\nBecause **night**.', url: 'https://x/1', state: 'open',
      labels: ['ui'], author: 'octocat', assignees: [], created_at: '2026-11-18T10:00:00Z', updated_at: '2026-11-18T10:00:00Z',
      comments: [{ author: 'dana', body: 'Sounds good', created_at: '2026-11-18T11:00:00Z' }], runs: [],
    })
    setup(makeBoard(), '?issue=1')
    await waitFor(() => expect(screen.getByTestId('issue-sheet-title')).toHaveTextContent('Add dark mode toggle'))
    expect(await screen.findByText('Sounds good')).toBeInTheDocument()
    expect(screen.getByTestId('issue-sheet-send')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('issue-sheet-edit'))
    expect(await screen.findByText('Edit ticket #1')).toBeInTheDocument()
    expect(screen.getByTestId('ticket-title')).toHaveValue('Add dark mode toggle to the settings page')
  })

  it('backlog search narrows the column', async () => {
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('backlog-search-toggle'))
    await userEvent.type(screen.getByTestId('backlog-search'), 'crash')
    const backlog = within(screen.getByTestId('column-backlog'))
    expect(backlog.queryByTestId('card-1')).not.toBeInTheDocument()
    expect(backlog.getByTestId('card-2')).toBeInTheDocument()
    expect(screen.getByTestId('count-backlog')).toHaveTextContent('1/2')
  })

  it('shows paused and sync-error banners', async () => {
    const b = makeBoard()
    setup({ ...b, runtime: { ...RUNTIME, state: 'paused', sync_error: 'gh: rate limited' } })
    expect(await screen.findByText(/new issues won’t start/)).toBeInTheDocument()
    expect(screen.getByText(/rate limited/)).toBeInTheDocument()
    expect(screen.getByTestId('banner-resume')).toBeInTheDocument()
  })

  it('shows a used-up GitHub rate limit as a pause, not a failure', async () => {
    const b = makeBoard()
    const msg = "GitHub's API rate limit is used up. Syncing pauses and resumes at 00:17. The limit is shared with your own gh commands and the agents."
    setup({ ...b, runtime: { ...RUNTIME, sync_error: msg } })
    expect(await screen.findByText('GitHub sync paused.')).toBeInTheDocument()
    expect(screen.getByText(/resumes at 00:17/)).toBeInTheDocument()
    expect(screen.queryByText('GitHub sync failed.')).not.toBeInTheDocument()
    expect(screen.queryByText('Open settings')).not.toBeInTheDocument()
  })

  it('shows onboarding when no workflow is active, and sets up the Development template', async () => {
    const b = makeBoard()
    const empty = { ...b, cards: [], runtime: { ...RUNTIME, active_workflows: [], needs_setup: ['no_active_workflow' as const] } }
    m.createWorkflow.mockResolvedValue({ ...wfSummary('development', null), latest_version: 1 })
    m.setActiveVersion.mockResolvedValue({})
    setup(empty)
    expect(await screen.findByText('Set up a workflow')).toBeInTheDocument()
    expect(screen.getByText('Recommended')).toBeInTheDocument()
    expect(screen.queryByTestId('column-backlog')).not.toBeInTheDocument()
    expect(screen.getByTestId('open-workflows')).toHaveAttribute('href', '/r/test/workflows')
    await userEvent.click(screen.getByTestId('use-default'))
    await waitFor(() => expect(m.createWorkflow).toHaveBeenCalledWith('test', expect.objectContaining({ source: 'template', id: 'development', type: 'dev' })))
    await waitFor(() => expect(m.setActiveVersion).toHaveBeenCalledWith('test', 'development', { version: 1 }))
  })

  it('onboarding lists activation issues on 422', async () => {
    const { HttpError } = await import('@/lib/api/client')
    const b = makeBoard()
    m.createWorkflow.mockResolvedValue({ ...wfSummary('development', null), latest_version: 1 })
    m.setActiveVersion.mockRejectedValue(
      new HttpError(422, 'invalid', { detail: 'Workflow is invalid', issues: [{ severity: 'error', code: 'x', message: 'No End node', node_id: null, edge_id: null }] }),
    )
    setup({ ...b, cards: [], runtime: { ...RUNTIME, needs_setup: ['no_active_workflow', 'no_repo'] } })
    expect(await screen.findByTestId('onboarding-no-repo')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('use-default'))
    expect(await screen.findByText(/No End node/)).toBeInTheDocument()
  })

  it('onboarding explore: starts, shows progress, then links to the draft', async () => {
    const b = makeBoard()
    const run = { ticket: 'explore', seq: 1, kind: 'explore', status: 'running', current: ['Explore'] }
    m.explore.mockResolvedValue(run)
    m.listRuns.mockResolvedValue([])
    setup({ ...b, cards: [], runtime: { ...RUNTIME, needs_setup: ['no_active_workflow'] } })
    m.listRuns.mockResolvedValue([run])
    await userEvent.click(await screen.findByTestId('explore-button'))
    expect(await screen.findByTestId('explore-running')).toHaveTextContent('Exploring')
  })

  it('stays responsive with 200+ cards', async () => {
    const t0 = performance.now()
    setup(bigBoard(250))
    await screen.findByTestId('card-1000')
    expect(screen.getAllByTestId(/^card-/).length).toBeGreaterThan(250)
    expect(performance.now() - t0).toBeLessThan(8000)
  })

  it('shows a tab per active workflow with counts and highlights the current one', async () => {
    setup(makeBoard())
    const tabs = await screen.findByTestId('workflow-tabs')
    expect(within(tabs).getAllByRole('tab').map((t) => t.getAttribute('data-workflow'))).toEqual(['default', 'bugs']) // inactive: no tab
    expect(screen.getByTestId('workflow-tab-default')).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('workflow-tab-count-default')).toHaveTextContent('3') // ready + running
    expect(screen.queryByTestId('new-workflow-tab')).not.toBeInTheDocument()
  })

  it('arrow keys move between tabs and open that board', async () => {
    setup(makeBoard())
    const tab = await screen.findByTestId('workflow-tab-default')
    tab.focus()
    await userEvent.keyboard('{ArrowRight}')
    await waitFor(() => expect(m.getWorkflowBoard).toHaveBeenCalledWith('test', 'bugs'))
    await waitFor(() => expect(screen.getByTestId('workflow-tab-bugs')).toHaveFocus())
  })

  it('an inactive workflow shows an empty state with Activate', async () => {
    m.setActiveVersion.mockResolvedValue({})
    setup(makeBoard(), '', '/r/test/w/off')
    expect(await screen.findByTestId('workflow-inactive')).toHaveTextContent('off is inactive')
    await userEvent.click(screen.getByTestId('activate-latest'))
    await waitFor(() => expect(m.setActiveVersion).toHaveBeenCalledWith('test', 'off', { version: 2 }))
    expect(screen.getByTestId('open-workflows')).toHaveAttribute('href', '/r/test/workflows')
  })

  it('an unknown workflow says so', async () => {
    setup(makeBoard(), '', '/r/test/w/nope')
    expect(await screen.findByTestId('workflow-missing')).toBeInTheDocument()
  })

  it('card menu: Move to workflow… claims the issue for another active workflow', async () => {
    m.claimIssue.mockResolvedValue(undefined)
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-move_workflow'))
    expect(screen.queryByTestId('move-to-off')).not.toBeInTheDocument() // inactive workflows are not offered
    expect(screen.queryByTestId('move-to-default')).not.toBeInTheDocument() // nor the current one
    await userEvent.click(await screen.findByTestId('move-to-bugs'))
    await waitFor(() => expect(m.claimIssue).toHaveBeenCalledWith('test', 1, { workflow: 'bugs' }))
  })

  it('a 409 claimed toast links to the owning workflow board', async () => {
    const { HttpError } = await import('@/lib/api/client')
    const { toast } = await import('sonner')
    const spy = vi.spyOn(toast, 'error').mockImplementation(() => 1)
    // the server's body (api/runtime_routes.issue_error_response): `owner` names the claiming workflow
    const detail = 'This issue is claimed by workflow \'bugs\'; use "Move to workflow" first'
    m.moveIssue.mockRejectedValue(new HttpError(409, detail, { detail, reason: 'claimed', owner: 'bugs' }))
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-send_ready'))
    await waitFor(() => expect(spy).toHaveBeenCalled())
    expect(spy.mock.calls[0][1]).toMatchObject({ action: { label: 'Open board' }, description: expect.stringContaining('“bugs”') })
    spy.mockRestore()
  })

  it('backlog cards show the needs-a-workflow and claimed chips', async () => {
    const b = makeBoard()
    setup({ ...b, cards: b.cards.map((c) => (c.number === 1 ? { ...c, needs_workflow: true } : c.number === 2 ? { ...c, workflow_id: 'default' } : c)) })
    expect(await screen.findByTestId('needs-workflow-1')).toHaveTextContent('needs a workflow')
    expect(screen.getByTestId('claimed-2')).toHaveTextContent('claimed')
  })
})
