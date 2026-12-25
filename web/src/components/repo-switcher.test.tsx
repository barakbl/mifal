import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { IS_MAC } from '@/hooks/use-hotkey'
import { api } from '@/lib/api/client'
import { REPOS, makeRepo } from '@/test/repos'
import { filter, RepoSwitcher, useRepoSwitcher } from './repo-switcher'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn() } }
})
const listRepos = api.listRepos as unknown as ReturnType<typeof vi.fn>

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname}</p>
}

function setup(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path="/r/:repo/*" element={<RepoSwitcher />} />
              <Route path="/*" element={<RepoSwitcher />} />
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
  useRepoSwitcher.setState({ open: false, search: '', enterPending: false })
  Element.prototype.scrollIntoView = vi.fn()
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  listRepos.mockResolvedValue({
    ...REPOS,
    repos: [...REPOS.repos, makeRepo({ id: 'gone', name: 'Gone repo', path: '/home/dev/gone', github: null, state: 'missing', position: 2 })],
  })
})

describe('RepoSwitcher', () => {
  it('shows the current repo and lets you switch, keeping the page kind', async () => {
    setup('/r/test/workflows')
    const trigger = await screen.findByTestId('repo-switcher')
    await waitFor(() => expect(trigger).toHaveTextContent('Test repo'))
    expect(trigger).toHaveTextContent('acme/widgets')
    await userEvent.click(trigger)
    const popup = await screen.findByTestId('repo-switcher-popup')
    expect(within(popup).getByTestId('repo-option-test')).toHaveAttribute('data-checked', 'true')
    await userEvent.click(within(popup).getByTestId('repo-option-other'))
    expect(screen.getByTestId('where')).toHaveTextContent('/r/other/workflows')
  })

  it('on a coarse pointer a tap on the path switches the repo (the full path is a long press)', async () => {
    window.matchMedia = ((q: string) => ({
      matches: q.includes('pointer: coarse') || q.includes('hover: none'), media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
    })) as unknown as typeof window.matchMedia
    setup('/r/test/workflows')
    await userEvent.click(await screen.findByTestId('repo-switcher'))
    const popup = await screen.findByTestId('repo-switcher-popup')
    await userEvent.click(within(popup).getByTestId('repo-option-other').querySelector('[data-hint]') as HTMLElement)
    expect(screen.getByTestId('where')).toHaveTextContent('/r/other/workflows')
  })

  it('filters by name, owner/repo and path, and flags missing repos', async () => {
    setup('/r/test')
    await userEvent.click(await screen.findByTestId('repo-switcher'))
    const input = await screen.findByTestId('repo-switcher-input')
    expect(screen.getByTestId('repo-option-gone')).toHaveTextContent('Missing')
    await userEvent.type(input, 'acme/other')
    await waitFor(() => expect(screen.queryByTestId('repo-option-test')).not.toBeInTheDocument())
    expect(screen.getByTestId('repo-option-other')).toBeInTheDocument()
    await userEvent.clear(input)
    await userEvent.type(input, '/home/dev/gone')
    await waitFor(() => expect(screen.queryByTestId('repo-option-other')).not.toBeInTheDocument())
    expect(screen.getByTestId('repo-option-gone')).toBeInTheDocument()
    // the footer items stay reachable while searching
    expect(screen.getByTestId('repo-switcher-add')).toBeInTheDocument()
  })

  it('"All repos" goes to the overview; outside a repo the trigger says so', async () => {
    setup('/r/test')
    await userEvent.click(await screen.findByTestId('repo-switcher'))
    await userEvent.click(await screen.findByTestId('repo-switcher-all'))
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/$/)
    expect(await screen.findByTestId('repo-switcher')).toHaveTextContent('All repos')
  })

  it('opens with the keyboard shortcut and picks with Enter', async () => {
    setup('/r/test')
    await screen.findByTestId('repo-switcher')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'K', shiftKey: true, metaKey: IS_MAC, ctrlKey: !IS_MAC }))
    const input = await screen.findByTestId('repo-switcher-input')
    await userEvent.type(input, 'other{Enter}')
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/r/other'))
  })
})

describe('RepoSwitcher (QA regressions)', () => {
  it('from the overview, typing a filter and Enter switches to the match (not "All repos")', async () => {
    setup('/')
    await userEvent.click(await screen.findByTestId('repo-switcher'))
    await userEvent.type(await screen.findByTestId('repo-switcher-input'), 'other{Enter}')
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/r/other'))
  })

  it('an Enter typed before the repos arrive switches to the top match once they do', async () => {
    let resolve: (v: unknown) => void = () => {}
    listRepos.mockReturnValue(new Promise((r) => { resolve = r }))
    setup('/')
    await userEvent.click(await screen.findByTestId('repo-switcher'))
    expect(await screen.findByTestId('repo-switcher-loading')).toBeInTheDocument()
    expect(screen.queryByTestId('repo-switcher-all')).toBeNull() // nothing an early Enter could pick
    await userEvent.type(screen.getByTestId('repo-switcher-input'), 'other{Enter}')
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/$/)
    resolve(REPOS)
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/r/other'))
  })

  it('says when nothing matches, keeping the footer actions', async () => {
    setup('/')
    await userEvent.click(await screen.findByTestId('repo-switcher'))
    await userEvent.type(await screen.findByTestId('repo-switcher-input'), 'zzz')
    expect(await screen.findByTestId('repo-switcher-empty')).toHaveTextContent('No repo matches.')
    expect(screen.getByTestId('repo-switcher-add')).toBeInTheDocument()
  })
})

describe('switcher filter (QA regressions)', () => {
  const kw = (name: string, id: string, github: string, path: string) => [name, id, github, path]
  it('ranks the footer items last while a query is typed, so Enter picks the repo', () => {
    const beta = filter('beta', 'beta', kw('Beta', 'beta', 'globex/gadgets', '/home/me/dev/beta'))
    expect(beta).toBeGreaterThan(filter('__all__', 'beta'))
    expect(beta).toBeGreaterThan(filter('__add__', 'beta'))
    expect(filter('__all__', '')).toBe(1)
  })
  it('matches substrings and path segments only, never letters scattered across the keywords', () => {
    const alpha = kw('Alpha', 'alpha', 'acme/widgets', '/tmp/mifal-e2e-xyz/alpha')
    expect(filter('alpha', 'gadgets', alpha)).toBe(0)
    expect(filter('alpha', 'widg', alpha)).toBeGreaterThan(0)
    expect(filter('alpha', 'mifal-e2e', alpha)).toBeGreaterThan(0)
    expect(filter('alpha', 'e2e', alpha)).toBe(0)
    expect(filter('alpha', 'xyz/alp', alpha)).toBeGreaterThan(0)
  })
})
