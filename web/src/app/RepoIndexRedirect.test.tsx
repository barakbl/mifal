import { waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { LegacyWorkflowRedirect, RepoIndexRedirect } from '@/app/RepoLayout'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { wf } from '@/features/workflows/testData'
import { api } from '@/lib/api/client'
import { setLastWorkflow } from '@/lib/repo'
import { ThemeProvider } from '@/app/theme'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listWorkflows: vi.fn() } }
})
const list = api.listWorkflows as unknown as ReturnType<typeof vi.fn>

const go = (path: string) =>
  renderApp(<ThemeProvider><RepoIndexRedirect /></ThemeProvider>, { path, route: '/r/:repo' })

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  const store = new Map<string, string>()
  vi.stubGlobal('localStorage', { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) })
})

describe('RepoIndexRedirect', () => {
  it('opens the last-used active workflow', async () => {
    list.mockResolvedValue([wf('a', 1), wf('b', 1), wf('c', null)])
    setLastWorkflow('widgets', 'b')
    const { router } = go('/r/widgets')
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/w/b'))
  })

  it('falls back to the first active workflow when the remembered one is inactive', async () => {
    list.mockResolvedValue([wf('a', 1), wf('c', null)])
    setLastWorkflow('widgets', 'c')
    const { router } = go('/r/widgets?issue=4')
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/w/a'))
    expect(router.state.location.search).toBe('?issue=4')
  })

  it('goes to the Workflows page when nothing is active', async () => {
    list.mockResolvedValue([wf('c', null)])
    const { router } = go('/r/widgets')
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/workflows'))
  })
})

describe('LegacyWorkflowRedirect', () => {
  it('maps /f/:name and /factories to the workflow routes', async () => {
    const r1 = renderApp(<LegacyWorkflowRedirect />, { path: '/r/widgets/f/Default', route: '/r/:repo/f/:name' })
    await waitFor(() => expect(r1.router.state.location.pathname).toBe('/r/widgets/workflows/default'))
    const r2 = renderApp(<LegacyWorkflowRedirect />, { path: '/r/widgets/factories', route: '/r/:repo/factories' })
    await waitFor(() => expect(r2.router.state.location.pathname).toBe('/r/widgets/workflows'))
  })

  it('maps a factory name with dots/uppercase/spaces to the id the migration gave it', async () => {
    const r = renderApp(<LegacyWorkflowRedirect />, { path: '/r/widgets/f/Review.Flow%20v2', route: '/r/:repo/f/:name' })
    await waitFor(() => expect(r.router.state.location.pathname).toBe('/r/widgets/workflows/review-flow-v2'))
  })
})
