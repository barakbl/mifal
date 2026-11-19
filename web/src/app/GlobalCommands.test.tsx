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
  return { ...mod, api: { listRepos: vi.fn(), listFactories: vi.fn(), getRuntime: vi.fn(), getBoard: vi.fn() } }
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
  m.listFactories.mockResolvedValue([{ name: 'alpha', description: '', node_count: 1, updated_at: '', has_draft: false }])
  m.getRuntime.mockResolvedValue({ state: 'running' })
})

describe('GlobalCommands', () => {
  it('inside a repo: repo commands plus switch-to for the other repos', async () => {
    setup('/r/test')
    await waitFor(() => expect(ids()).toContain('repos.switch.other'))
    expect(ids()).toEqual(expect.arrayContaining(['nav.board', 'nav.factories', 'nav.settings', 'runtime.sync', 'factory.new', 'repos.add', 'repos.all', 'nav.global-settings']))
    expect(ids()).not.toContain('repos.switch.test')
    await waitFor(() => expect(ids()).toContain('nav.open.alpha'))
    expect(useCommandStore.getState().commands['repos.switch.other'].title).toBe('Switch to Other repo')
  })

  it('outside a repo: no board/factory/runtime commands', async () => {
    setup('/')
    await waitFor(() => expect(ids()).toContain('repos.switch.test'))
    expect(ids()).toContain('repos.switch.other')
    expect(ids().filter((i) => /^(nav\.(board|factories|settings|open)|runtime\.|factory\.|issue\.)/.test(i))).toEqual([])
  })

  it('in a missing repo: no repo commands and no requests to it (they would only 409)', async () => {
    m.listRepos.mockResolvedValue({ ...REPOS, repos: [makeRepo({ state: 'missing' }), REPOS.repos[1]] })
    setup('/r/test')
    await waitFor(() => expect(ids()).toContain('repos.switch.other'))
    expect(ids().filter((i) => /^(nav\.(board|factories|settings|open)|runtime\.|factory\.)/.test(i))).toEqual([])
    expect(m.listFactories).not.toHaveBeenCalled()
    expect(m.getRuntime).not.toHaveBeenCalled()
  })
})
