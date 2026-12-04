import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { useCommandStore } from '@/app/commands'
import { api } from '@/lib/api/client'
import { REPOS, makeRepo } from '@/test/repos'
import { GlobalCommands } from './GlobalCommands'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), listWorkflows: vi.fn(), getRuntime: vi.fn(), getWorkflowBoard: vi.fn(), listWorkflowTypes: vi.fn(), listWorkflowTemplates: vi.fn(), setActiveVersion: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function setup(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/r/:repo/*" element={<GlobalCommands />} />
            <Route path="/*" element={<GlobalCommands />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}

const ids = () => Object.keys(useCommandStore.getState().commands)

beforeEach(() => {
  vi.resetAllMocks()
  useCommandStore.setState({ commands: {}, open: false })
  m.listRepos.mockResolvedValue(REPOS)
  const meta = (id: string, active_version: number | null) => ({ id, name: id.toUpperCase(), description: 'd', type: 'dev', created_at: '', active_version, filter_labels: [] })
  m.listWorkflows.mockResolvedValue([
    { meta: meta('alpha', 1), latest_version: 1, has_draft: false, draft_updated_at: null, node_count: 3, counts: {}, issues: [] },
    { meta: meta('beta', null), latest_version: 2, has_draft: false, draft_updated_at: null, node_count: 3, counts: {}, issues: [] },
  ])
  m.listWorkflowTypes.mockResolvedValue([])
  m.listWorkflowTemplates.mockResolvedValue([]) // the New workflow dialog lists a type's templates
  m.getRuntime.mockResolvedValue({ state: 'running' })
})

describe('GlobalCommands', () => {
  it('inside a repo: repo commands plus switch-to for the other repos', async () => {
    setup('/r/test')
    await waitFor(() => expect(ids()).toContain('repos.switch.other'))
    expect(ids()).toEqual(expect.arrayContaining(['nav.board', 'nav.workflows', 'nav.settings', 'runtime.sync', 'workflow.new', 'repos.add', 'repos.all', 'nav.global-settings']))
    // every destination of the header, More menu and sheet is a palette command
    expect(ids()).toEqual(expect.arrayContaining(['nav.dashboard', 'nav.knowledge', 'nav.followups', 'nav.logs', 'nav.toggles', 'nav.skills']))
    expect(useCommandStore.getState().commands['nav.settings'].title).toBe('Go to Repo settings')
    expect(useCommandStore.getState().commands['nav.global-settings'].title).toBe('Global settings')
    expect(ids()).not.toContain('repos.switch.test')
    await waitFor(() => expect(ids()).toContain('nav.board.alpha'))
    expect(ids()).toEqual(expect.arrayContaining(['nav.edit.alpha', 'nav.edit.beta', 'workflow.deactivate.alpha', 'workflow.activate.beta']))
    expect(ids()).not.toContain('nav.board.beta') // inactive: no board
    expect(useCommandStore.getState().commands['nav.board.alpha'].title).toBe('Open board: ALPHA')
    expect(useCommandStore.getState().commands['repos.switch.other'].title).toBe('Switch to Other repo')
  })

  it('outside a repo: no board/workflow/runtime commands', async () => {
    setup('/')
    await waitFor(() => expect(ids()).toContain('repos.switch.test'))
    expect(ids()).toContain('repos.switch.other')
    expect(ids().filter((i) => /^(nav\.(board|workflows|settings|knowledge|followups|logs|edit)|runtime\.|workflow\.|issue\.)/.test(i))).toEqual([])
  })

  it('in a missing repo: no repo commands and no requests to it (they would only 409)', async () => {
    m.listRepos.mockResolvedValue({ ...REPOS, repos: [makeRepo({ state: 'missing' }), REPOS.repos[1]] })
    setup('/r/test')
    await waitFor(() => expect(ids()).toContain('repos.switch.other'))
    expect(ids().filter((i) => /^(nav\.(board|workflows|settings|knowledge|followups|logs|edit)|runtime\.|workflow\.)/.test(i))).toEqual([])
    expect(m.listWorkflows).not.toHaveBeenCalled()
    expect(m.getRuntime).not.toHaveBeenCalled()
  })
})
