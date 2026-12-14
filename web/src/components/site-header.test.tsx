import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import { REPOS } from '@/test/repos'
import { SiteHeader } from './site-header'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn() } }
})
const listRepos = api.listRepos as unknown as ReturnType<typeof vi.fn>

function setup(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path="/r/:repo/*" element={<SiteHeader />} />
              <Route path="/*" element={<SiteHeader />} />
            </Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  listRepos.mockResolvedValue(REPOS)
})

describe('SiteHeader crumb', () => {
  it('links the repo crumb to the Daily start page', async () => {
    const { container } = setup('/r/test/workflows')
    const crumb = await screen.findByTestId('crumb-repo')
    expect(crumb).toHaveAttribute('href', '/r/test/daily')
    expect(container.querySelector('#crumb-repo')).toBe(crumb)
  })

  it('marks the crumb as the current page on the Daily pages only', async () => {
    const { unmount } = setup('/r/test/daily/2026-12-01')
    expect(await screen.findByTestId('crumb-repo')).toHaveAttribute('aria-current', 'page')
    unmount()
    setup('/r/test/workflows')
    expect(await screen.findByTestId('crumb-repo')).not.toHaveAttribute('aria-current')
  })

  it('has no crumb outside a repo', async () => {
    setup('/')
    await screen.findByTestId('repo-switcher')
    expect(screen.queryByTestId('crumb-repo')).toBeNull()
  })
})
