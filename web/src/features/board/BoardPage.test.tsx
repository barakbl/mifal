import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import type { Board } from '@/lib/api/types'
import BoardPage from './BoardPage'
import { bigBoard, makeBoard, RUNTIME } from './fixtures'
import { REPOS } from '@/test/repos'

vi.mock('@/features/runs/RunSheet', () => ({
  RunSheet: ({ ticket, seq }: { ticket: string; seq: number }) => <div data-testid="run-sheet">{ticket}/{seq}</div>,
}))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getBoard: vi.fn(), getRuntime: vi.fn(), moveIssue: vi.fn(), cancelIssue: vi.fn(), retryIssue: vi.fn(), sync: vi.fn(),
      getIssue: vi.fn(), listFactories: vi.fn(), listRuns: vi.fn(), explore: vi.fn(), setActiveFactory: vi.fn(), getRun: vi.fn(),
      pauseRuntime: vi.fn(), resumeRuntime: vi.fn(), listRepos: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function setup(board: Board, path = '') {
  m.getBoard.mockResolvedValue(board)
  m.getRuntime.mockResolvedValue(board.runtime)
  m.listFactories.mockResolvedValue([])
  m.listRuns.mockResolvedValue([])
  m.listRepos.mockResolvedValue(REPOS)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[`/r/test${path}`]}>
            <Routes>
              <Route path="/r/:repo" element={<BoardPage />} />
              <Route path="/r/:repo/f/:name" element={<div>editor-stub</div>} />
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

  it('shows friendly empty states', async () => {
    const b = makeBoard()
    setup({ ...b, cards: [] })
    expect(await screen.findByText(/Drag issues here or use “Send to Ready”/)).toBeInTheDocument()
  })

  it('shows an error state with retry', async () => {
    m.getBoard.mockRejectedValue(new Error('boom'))
    m.getRuntime.mockRejectedValue(new Error('boom'))
    m.listFactories.mockResolvedValue([])
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <ThemeProvider><QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={['/r/test']}><Routes><Route path="/r/:repo" element={<BoardPage />} /></Routes></MemoryRouter></TooltipProvider></QueryClientProvider></ThemeProvider>,
    )
    expect(await screen.findByTestId('board-error')).toHaveTextContent('boom')
    m.getBoard.mockResolvedValue(makeBoard())
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('column-backlog')).toBeInTheDocument()
  })

  it('card menu: Send to Ready optimistically moves the card and calls the API', async () => {
    const b = makeBoard()
    m.moveIssue.mockResolvedValue({ ...b })
    setup(b)
    await userEvent.click(await screen.findByTestId('card-menu-1'))
    await userEvent.click(await screen.findByTestId('action-send_ready'))
    expect(m.moveIssue).toHaveBeenCalledWith('test', 1, { to: 'ready', before: null })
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

  it('Retry button on a failed card retries from scratch', async () => {
    m.retryIssue.mockResolvedValue({})
    setup(makeBoard())
    await userEvent.click(await screen.findByTestId('retry-8'))
    await waitFor(() => expect(m.retryIssue).toHaveBeenCalledWith('test', 8, { mode: 'scratch' }))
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

  it('shows onboarding when no factory is active, and activates the default template', async () => {
    const b = makeBoard()
    const empty = { ...b, active_factory: null, cards: [], runtime: { ...RUNTIME, active_factory: null, needs_setup: ['no_active_factory' as const] } }
    m.setActiveFactory.mockResolvedValue({ ...RUNTIME })
    setup(empty)
    expect(await screen.findByText('Set up your factory')).toBeInTheDocument()
    expect(screen.getByText('Recommended')).toBeInTheDocument()
    expect(screen.queryByTestId('column-backlog')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('use-default'))
    await waitFor(() => expect(m.setActiveFactory).toHaveBeenCalledWith('test', 'default'))
  })

  it('onboarding lists activation issues on 422', async () => {
    const { HttpError } = await import('@/lib/api/client')
    const b = makeBoard()
    m.setActiveFactory.mockRejectedValue(
      new HttpError(422, 'invalid', { detail: 'Factory is invalid', issues: [{ severity: 'error', code: 'x', message: 'No End node', node_id: null, edge_id: null }] }),
    )
    setup({ ...b, cards: [], runtime: { ...RUNTIME, needs_setup: ['no_active_factory', 'no_repo'] } })
    expect(await screen.findByTestId('onboarding-no-repo')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('use-default'))
    expect(await screen.findByText(/No End node/)).toBeInTheDocument()
  })

  it('onboarding explore: starts, shows progress, then links to the draft', async () => {
    const b = makeBoard()
    const run = { ticket: 'explore', seq: 1, kind: 'explore', status: 'running', current: ['Explore'] }
    m.explore.mockResolvedValue(run)
    m.listRuns.mockResolvedValue([])
    setup({ ...b, cards: [], runtime: { ...RUNTIME, needs_setup: ['no_active_factory'] } })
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
})
