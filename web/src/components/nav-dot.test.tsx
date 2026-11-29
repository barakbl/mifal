import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { featuresOn } from '@/test/features'
import { AppNav } from './app-nav'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
})

describe('AppNav Toggles dot', () => {
  it('shows a dot on Toggles while a declared toggle is new', async () => {
    m.getFeatures.mockResolvedValue({ ...featuresOn(), new: ['mifal-167-umbrellas'] })
    renderApp(<AppNav />, { path: '/r/widgets', route: '/r/:repo' })
    const dot = await screen.findByTestId('nav-dot')
    expect(screen.getByTestId('nav-toggles')).toContainElement(dot)
  })

  it('shows no dot when nothing is new, or the toggles cannot be read', async () => {
    m.getFeatures.mockResolvedValue(featuresOn())
    const { unmount } = renderApp(<AppNav />, { path: '/r/widgets', route: '/r/:repo' })
    await waitFor(() => expect(m.getFeatures).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByTestId('nav-dot')).toBeNull()
    unmount()
    m.getFeatures.mockRejectedValue(new Error('boom'))
    renderApp(<AppNav />, { path: '/r/widgets', route: '/r/:repo' })
    await screen.findByTestId('nav-toggles')
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByTestId('nav-dot')).toBeNull()
  })
})
