import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api, HttpError } from '@/lib/api/client'
import { REPOS } from '@/test/repos'
import FactoriesPage from './FactoriesPage'
import { NewFactoryDialog, validateName } from './NewFactoryDialog'
import { relativeTime } from './format'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listFactories: vi.fn(), createFactory: vi.fn(), deleteFactory: vi.fn(),
      getRuntime: vi.fn(), setActiveFactory: vi.fn(), explore: vi.fn(), listRuns: vi.fn(), listRepos: vi.fn(),
    },
  }
})

type Fn = ReturnType<typeof vi.fn>
const mocked = api as unknown as Record<
  'listFactories' | 'createFactory' | 'deleteFactory' | 'getRuntime' | 'setActiveFactory' | 'explore' | 'listRuns' | 'listRepos',
  Fn
>
const runtime = (active_factory: string | null) => ({
  state: 'running', external_owner: null, active_factory, repo: 'acme/web', running: 0, queued: 0,
  max_concurrent: 3, last_sync_at: null, sync_error: null, needs_setup: [],
})

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={['/r/test/factories']}>
            <Routes>
              <Route path="/r/:repo/factories" element={<><FactoriesPage /><NewFactoryDialog /></>} />
              <Route path="/r/:repo/f/:name" element={<div>editor-stub</div>} />
              <Route path="/r/:repo/runs/:ticket/:seq" element={<div>run-stub</div>} />
            </Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}

const summary = (name: string, extra = {}) => ({
  name, description: `${name} desc`, node_count: 4, updated_at: new Date().toISOString(), has_draft: false, ...extra,
})

beforeEach(() => {
  vi.resetAllMocks()
  mocked.getRuntime.mockResolvedValue(runtime(null))
  mocked.listRepos.mockResolvedValue(REPOS)
})

describe('FactoriesPage', () => {
  it('renders cards with draft badge', async () => {
    mocked.listFactories.mockResolvedValue([summary('alpha', { has_draft: true }), summary('beta')])
    renderPage()
    const cards = await screen.findAllByTestId('factory-card')
    expect(cards.map((c) => c.getAttribute('data-name'))).toEqual(['alpha', 'beta'])
    expect(screen.getByText('Draft')).toBeInTheDocument()
  })

  it('shows empty state with template CTA', async () => {
    mocked.listFactories.mockResolvedValue([])
    renderPage()
    expect(await screen.findByText('Start from template')).toBeInTheDocument()
  })

  it('shows error state with retry', async () => {
    mocked.listFactories.mockRejectedValueOnce(new Error('boom'))
    renderPage()
    expect(await screen.findByText(/Couldn’t load factories/)).toBeInTheDocument()
    mocked.listFactories.mockResolvedValue([summary('alpha')])
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('factory-card')).toBeInTheDocument()
  })

  it('creates a factory from the dialog and navigates to the editor', async () => {
    mocked.listFactories.mockResolvedValue([summary('alpha')])
    mocked.createFactory.mockResolvedValue({ name: 'newone' })
    renderPage()
    await screen.findByTestId('factory-card')
    await userEvent.click(screen.getByTestId('new-factory-button'))
    const input = await screen.findByTestId('new-factory-name')
    expect(screen.getByTestId('new-factory-source-template')).toHaveAttribute('aria-checked', 'true')
    await userEvent.type(input, 'alpha')
    expect(screen.getByTestId('new-factory-submit')).toBeDisabled()
    expect(screen.getByText(/already exists/)).toBeInTheDocument()
    await userEvent.clear(input)
    await userEvent.type(input, 'newone')
    await userEvent.click(screen.getByTestId('new-factory-source-empty'))
    await userEvent.type(input, '{Enter}')
    await waitFor(() => expect(mocked.createFactory).toHaveBeenCalledWith('test', { name: 'newone', source: 'empty' }))
    expect(await screen.findByText('editor-stub')).toBeInTheDocument()
  })
})

describe('active factory', () => {
  it('shows the active line and badge, and sorts the active factory first', async () => {
    mocked.listFactories.mockResolvedValue([summary('alpha'), summary('beta'), summary('gamma')])
    mocked.getRuntime.mockResolvedValue(runtime('gamma'))
    renderPage()
    expect(await screen.findByTestId('active-factory-line')).toHaveTextContent('Active factory: gamma')
    await waitFor(() => {
      const cards = screen.getAllByTestId('factory-card')
      expect(cards.map((c) => c.getAttribute('data-name'))).toEqual(['gamma', 'alpha', 'beta'])
    })
    const badges = screen.getAllByTestId('active-badge')
    expect(badges).toHaveLength(1)
    expect(badges[0].closest('[data-testid="factory-card"]')).toHaveAttribute('data-name', 'gamma')
  })

  it('says so when nothing is active', async () => {
    mocked.listFactories.mockResolvedValue([summary('alpha')])
    renderPage()
    expect(await screen.findByTestId('active-factory-line')).toHaveTextContent(/No active factory/)
    expect(screen.queryByTestId('active-badge')).toBeNull()
  })

  it('activates from the card menu', async () => {
    mocked.listFactories.mockResolvedValue([summary('alpha')])
    mocked.setActiveFactory.mockResolvedValue(runtime('alpha'))
    renderPage()
    await userEvent.click(await screen.findByTestId('factory-card-menu'))
    await userEvent.click(await screen.findByRole('menuitem', { name: /set as active/i }))
    await waitFor(() => expect(mocked.setActiveFactory).toHaveBeenCalledWith('test', 'alpha'))
  })

  it('lists validation issues when activation is rejected (422)', async () => {
    mocked.listFactories.mockResolvedValue([summary('alpha')])
    const body = {
      detail: 'invalid factory',
      issues: [
        { severity: 'error', code: 'no-start', message: 'Add a Start node: every factory needs exactly one.', node_id: null, edge_id: null },
        { severity: 'warning', code: 'no-end', message: 'No End node: issues will never finish.', node_id: null, edge_id: null },
      ],
    }
    mocked.setActiveFactory.mockRejectedValue(new HttpError(422, 'invalid factory', body))
    renderPage()
    await userEvent.click(await screen.findByTestId('factory-card-menu'))
    await userEvent.click(await screen.findByRole('menuitem', { name: /set as active/i }))
    const dialog = await screen.findByTestId('activation-issues-dialog')
    expect(dialog).toHaveTextContent('Add a Start node')
    expect(screen.getAllByTestId('activation-issue').map((e) => e.getAttribute('data-severity'))).toEqual(['error', 'warning'])
    expect(screen.getByText(/Can’t activate alpha/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Open in editor' }))
    expect(await screen.findByText('editor-stub')).toBeInTheDocument()
  })
})

describe('explore option', () => {
  async function openExplore() {
    mocked.listFactories.mockResolvedValue([summary('alpha')])
    renderPage()
    await screen.findByTestId('factory-card')
    await userEvent.click(screen.getByTestId('new-factory-button'))
    await userEvent.click(await screen.findByTestId('new-factory-source-explore'))
  }

  it('needs no name, explains itself and starts an explore run', async () => {
    mocked.explore.mockResolvedValue({ ticket: 'explore', seq: 3 })
    await openExplore()
    expect(screen.queryByTestId('new-factory-name')).toBeNull()
    expect(screen.getByTestId('new-factory-source-explore')).toHaveTextContent(/reads your code/i)
    await userEvent.click(screen.getByTestId('new-factory-submit'))
    await waitFor(() => expect(mocked.explore).toHaveBeenCalledTimes(1))
    expect(await screen.findByText('run-stub')).toBeInTheDocument()
    expect(mocked.createFactory).not.toHaveBeenCalled()
  })

  it('links to the explore run that is already in progress (409)', async () => {
    mocked.explore.mockRejectedValue(new HttpError(409, 'explore already running'))
    mocked.listRuns.mockResolvedValue([{ ticket: 'explore', seq: 2, status: 'running' }])
    await openExplore()
    await userEvent.click(screen.getByTestId('new-factory-submit'))
    const note = await screen.findByTestId('explore-running')
    expect(within(note).getByRole('link', { name: 'View it' })).toHaveAttribute('href', '/r/test/runs/explore/2')
  })
})

describe('helpers', () => {
  it('validates names', () => {
    expect(validateName('', [])).toBeNull()
    expect(validateName('-bad', [])).toMatch(/start/)
    expect(validateName('bad name', [])).toMatch(/only/)
    expect(validateName('Dup', ['dup'])).toMatch(/exists/)
    expect(validateName('ok-1.x', [])).toBeNull()
  })
  it('formats relative time', () => {
    const now = Date.now()
    expect(relativeTime(new Date(now - 5000).toISOString(), now)).toBe('just now')
    expect(relativeTime(new Date(now - 3 * 3600_000).toISOString(), now)).toBe('3 hours ago')
  })
})
