import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { useRelocateRepoDialog } from '@/features/repos/RelocateRepoDialog'
import { api } from '@/lib/api/client'
import { REPOS, makeRepo } from '@/test/repos'
import { LegacyRedirect, RepoLayout } from './RepoLayout'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), setLastRepo: vi.fn(), getRuntime: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function Where() {
  return <p data-testid="where">{useLocation().pathname + useLocation().search}</p>
}

function setup(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path="/" element={<div>overview</div>} />
              <Route path="/settings" element={<div>global settings</div>} />
              <Route path="/r/:repo" element={<RepoLayout />}>
                <Route index element={<div>board</div>} />
                <Route path="factories" element={<div>factories</div>} />
                <Route path="f/:name" element={<div>editor</div>} />
              </Route>
              <Route path="/factories" element={<LegacyRedirect to={() => '/factories'} />} />
              <Route path="/f/:name" element={<LegacyRedirect to={(p) => `/f/${p.name}`} />} />
            </Routes>
            <Where />
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({
    matches: false, media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(),
  })) as unknown as typeof window.matchMedia
  m.listRepos.mockResolvedValue(REPOS)
  m.setLastRepo.mockResolvedValue(undefined)
  m.getRuntime.mockResolvedValue(undefined)
})

describe('RepoLayout', () => {
  it('renders the page and records the repo as the last one', async () => {
    setup('/r/other/factories')
    expect(await screen.findByText('factories')).toBeInTheDocument()
    await waitFor(() => expect(m.setLastRepo).toHaveBeenCalledWith('other'))
  })

  it('shows "Repo not found" for an unknown id, linking to the overview', async () => {
    setup('/r/nope')
    expect(await screen.findByTestId('repo-not-found')).toHaveTextContent('nope')
    expect(m.setLastRepo).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('link', { name: /see all repos/i }))
    expect(await screen.findByText('overview')).toBeInTheDocument()
  })

  it('shows "Repo folder missing" with Relocate and Remove', async () => {
    m.listRepos.mockResolvedValue({ ...REPOS, repos: [makeRepo({ id: 'gone', name: 'Gone repo', state: 'missing', path: '/dev/gone' })] })
    setup('/r/gone')
    expect(await screen.findByRole('heading', { name: 'Repo folder missing' })).toBeInTheDocument()
    expect(screen.getByText('/dev/gone')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('repo-relocate'))
    expect(useRelocateRepoDialog.getState()).toMatchObject({ repoId: 'gone' })
    await userEvent.click(screen.getByTestId('repo-remove'))
    expect(await screen.findByText('global settings')).toBeInTheDocument()
  })
})

describe('legacy redirects', () => {
  it('sends /f/:name to the last repo', async () => {
    setup('/f/default')
    expect(await screen.findByText('editor')).toBeInTheDocument()
    expect(screen.getByTestId('where')).toHaveTextContent('/r/test/f/default')
  })

  it('falls back to the overview when there is no last repo', async () => {
    m.listRepos.mockResolvedValue({ ...REPOS, last_repo: null })
    setup('/factories')
    expect(await screen.findByText('overview')).toBeInTheDocument()
  })
})
