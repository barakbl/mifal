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
import { RepoSwitcher, useRepoSwitcher } from './repo-switcher'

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
  useRepoSwitcher.setState({ open: false })
  Element.prototype.scrollIntoView = vi.fn()
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  listRepos.mockResolvedValue({
    ...REPOS,
    repos: [...REPOS.repos, makeRepo({ id: 'gone', name: 'Gone repo', path: '/home/dev/gone', github: null, state: 'missing', position: 2 })],
  })
})

describe('RepoSwitcher', () => {
  it('shows the current repo and lets you switch, keeping the page kind', async () => {
    setup('/r/test/factories')
    const trigger = await screen.findByTestId('repo-switcher')
    await waitFor(() => expect(trigger).toHaveTextContent('Test repo'))
    expect(trigger).toHaveTextContent('acme/widgets')
    await userEvent.click(trigger)
    const popup = await screen.findByTestId('repo-switcher-popup')
    expect(within(popup).getByTestId('repo-option-test')).toHaveAttribute('data-checked', 'true')
    await userEvent.click(within(popup).getByTestId('repo-option-other'))
    expect(screen.getByTestId('where')).toHaveTextContent('/r/other/factories')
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
