import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { NavBadge } from './app-nav'
import { AppNav } from './header-nav'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => vi.resetAllMocks())

describe('NavBadge', () => {
  it('renders nothing for zero, the count otherwise, capped at 99+', () => {
    const { rerender, container } = render(<NavBadge count={0} />)
    expect(container).toBeEmptyDOMElement()
    rerender(<NavBadge count={4} />)
    expect(screen.getByTestId('nav-badge')).toHaveTextContent('4')
    expect(screen.getByLabelText('4 pending')).toBeInTheDocument()
    rerender(<NavBadge count={120} />)
    expect(screen.getByTestId('nav-badge')).toHaveTextContent('99+')
  })
})

describe('AppNav Knowledge badge', () => {
  it('shows the brain review count on the Knowledge item', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo({ knowledge_pending: 3 })]))
    renderApp(<AppNav />, { path: '/r/widgets', route: '/r/:repo' })
    expect(await screen.findByTestId('nav-badge')).toHaveTextContent('3')
  })

  it('shows no badge when nothing waits for review', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo({ knowledge_pending: 0 })]))
    renderApp(<AppNav />, { path: '/r/widgets', route: '/r/:repo' })
    await screen.findByTestId('nav-knowledge')
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByTestId('nav-badge')).toBeNull()
  })
})
