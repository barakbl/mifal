import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import { featuresOn } from '@/test/features'
import { REPOS } from '@/test/repos'
import { SiteHeader } from './site-header'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn() } }
})
const listRepos = api.listRepos as unknown as ReturnType<typeof vi.fn>
const getFeatures = api.getFeatures as unknown as ReturnType<typeof vi.fn>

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
  getFeatures.mockResolvedValue(featuresOn())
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

describe('SiteHeader logo and quick add', () => {
  it('opens the repo Ideas page from the logo and offers the quick add inside a repo', async () => {
    const { container } = setup('/r/test/workflows')
    await screen.findByTestId('crumb-repo')
    const logo = container.querySelector('a[data-action="nav"]')
    expect(logo).toHaveAttribute('href', '/r/test/ideas')
    expect(screen.getByTestId('quick-add-idea')).toBeInTheDocument()
  })

  it('outside a repo the logo opens the Ideas page of the last repo, and there is no quick add', async () => {
    const { container } = setup('/')
    await screen.findByTestId('repo-switcher')
    await vi.waitFor(() => expect(container.querySelector('a[data-action="nav"]')).toHaveAttribute('href', '/r/test/ideas'))
    expect(screen.queryByTestId('quick-add-idea')).toBeNull()
  })
})

describe('SiteHeader logo with the Lab on (#1424)', () => {
  it('opens the Inbox with data-action="home" while mifal-1384-lab is on', async () => {
    getFeatures.mockResolvedValue(featuresOn('mifal-1384-lab'))
    const { container } = setup('/r/test/workflows')
    await vi.waitFor(() => expect(container.querySelector('a[data-action="home"]')).toHaveAttribute('href', '/inbox'))
    expect(container.querySelector('a[data-action="home"]')).toHaveAttribute('aria-label', 'mifal: Inbox')
    expect(container.querySelector('a[data-action="nav"]')).toBeNull()
  })
})
