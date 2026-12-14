import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { useRelocateRepoDialog } from '@/features/repos/RelocateRepoDialog'
import { api } from '@/lib/api/client'
import { REPOS, makeRepo } from '@/test/repos'
import { LegacyRedirect, OLD_LAYOUT_MARKER, RepoLayout } from './RepoLayout'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), setLastRepo: vi.fn(), getRuntime: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function Where() {
  return <p data-testid="where">{useLocation().pathname + useLocation().search}</p>
}

/** A page with local state, to prove switching repos remounts it. */
function Counter() {
  const [n, setN] = useState(0)
  return (
    <>
      <button type="button" onClick={() => setN(n + 1)}>count {n}</button>
      <Link to="/r/other/counter">to other</Link>
    </>
  )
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
                <Route path="counter" element={<Counter />} />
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

describe('RepoLayout old layout page', () => {
  // the sentence server/src/mifal/old_layout.py sends (old_layout_problem), with its two variable parts filled in
  const SERVER_SENTENCE =
    'This repo still has the old factories folder, and this mifal can no longer migrate it: in your mifal clone, run `git checkout abc1234`, start mifal once so it migrates this repo, then check out your usual branch again. Nothing was changed.'

  it('the marker is in the real server sentence', () => {
    expect(SERVER_SENTENCE).toContain(OLD_LAYOUT_MARKER)
  })

  it('shows the old-layout page, not "Repo folder missing", for the server sentence', async () => {
    m.listRepos.mockResolvedValue({ ...REPOS, repos: [makeRepo({ id: 'old', name: 'Old', state: 'missing', state_detail: SERVER_SENTENCE })] })
    setup('/r/old')
    expect(await screen.findByTestId('repo-old-layout')).toHaveTextContent('can no longer migrate it')
    expect(screen.queryByTestId('repo-missing')).toBeNull()
  })
})

describe('RepoLayout (QA regressions)', () => {
  it('remounts the page when the repo changes, so local state never leaks across repos', async () => {
    setup('/r/test/counter')
    await userEvent.click(await screen.findByRole('button', { name: 'count 0' }))
    expect(screen.getByRole('button', { name: 'count 1' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('link', { name: 'to other' }))
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/r/other/counter'))
    expect(screen.getByRole('button', { name: 'count 0' })).toBeInTheDocument()
  })

  it('explains why a repo could not be opened', async () => {
    m.listRepos.mockResolvedValue({
      ...REPOS,
      repos: [makeRepo({ id: 'bad', state: 'missing', state_detail: '~/dev/bad could not be opened: bad YAML' })],
    })
    setup('/r/bad')
    expect(await screen.findByTestId('repo-missing-detail')).toHaveTextContent('bad YAML')
  })

  it('does not repeat the plain "no longer exists" detail', async () => {
    m.listRepos.mockResolvedValue({
      ...REPOS, repos: [makeRepo({ id: 'gone', state: 'missing', state_detail: '~/dev/gone no longer exists' })],
    })
    setup('/r/gone')
    expect(await screen.findByTestId('repo-missing')).toBeInTheDocument()
    expect(screen.queryByTestId('repo-missing-detail')).toBeNull()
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
