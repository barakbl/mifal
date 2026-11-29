import { act, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useCommandStore } from '@/app/commands'
import { makeList, makeRepo, renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { KnowledgeCommands } from './KnowledgeCommands'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  useCommandStore.setState({ commands: {} })
})

describe('KnowledgeCommands', () => {
  it('has no pending count in the title when the brain has nothing to review', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo({ knowledge_pending: 0 })]))
    renderApp(<KnowledgeCommands />, { path: '/r/widgets', route: '/r/:repo' })
    await vi.waitFor(() => expect(useCommandStore.getState().commands['nav.knowledge']?.title).toBe('Go to Knowledge'))
  })

  it('registers "Go to Knowledge" with the pending count and navigates', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo({ knowledge_pending: 3 })]))
    const { router } = renderApp(<KnowledgeCommands />, { path: '/r/widgets', route: '/r/:repo' })
    await vi.waitFor(() => expect(useCommandStore.getState().commands['nav.knowledge']?.title).toBe('Go to Knowledge (3 pending)'))
    act(() => useCommandStore.getState().commands['nav.knowledge'].run())
    await vi.waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/knowledge'))
    expect(screen).toBeDefined()
  })

  it('registers nothing outside a usable repo', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo({ state: 'missing' })]))
    renderApp(<KnowledgeCommands />, { path: '/r/widgets', route: '/r/:repo' })
    await new Promise((r) => setTimeout(r, 30))
    expect(useCommandStore.getState().commands['nav.knowledge']).toBeUndefined()
    renderApp(<KnowledgeCommands />, { path: '/', route: '/' })
    expect(useCommandStore.getState().commands['nav.knowledge']).toBeUndefined()
  })
})
