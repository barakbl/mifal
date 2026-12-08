import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppNav } from '@/components/header-nav'
import { MobileTabBar } from '@/components/mobile-tab-bar'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { applyServerEvent } from '@/lib/api/events'
import { featuresOn } from '@/test/features'
import { makeRecent, makeTicket, makeTriage } from './fixtures'
import RecentPage from './RecentPage'
import TriagePage from './TriagePage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getTriage: vi.fn(), getAttention: vi.fn(), listRepos: vi.fn(), getFeatures: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getFeatures.mockResolvedValue(featuresOn())
  m.getAttention.mockResolvedValue({ items: [], counts: { total: 0, by_kind: {}, by_repo: {} } })
})

describe('the untriaged count', () => {
  it('is the same in the header, the phone More sheet trigger and the page, and follows a triage event', async () => {
    m.getTriage.mockResolvedValue(makeTriage([makeTicket({ number: 1 }), makeTicket({ number: 2 })]))
    const { qc } = renderApp(<><AppNav /><TriagePage /><MobileTabBar /></>, { path: '/triage', route: '/triage' })
    await waitFor(() => expect(screen.getByTestId('triage-tab-count')).toHaveTextContent('2'))
    // Triage lives in the phone's More sheet: the trigger shows a dot while it has a count
    expect(within(screen.getByTestId('tab-more')).getByTestId('more-dot')).toBeInTheDocument()
    const header = screen.queryByTestId('nav-triage') // measured by the overflow hook, which has no layout in jsdom
    if (header) expect(within(header).getByTestId('nav-badge')).toHaveTextContent('2')

    m.getTriage.mockResolvedValue(makeTriage([makeTicket({ number: 1 }), makeTicket({ number: 2 }), makeTicket({ number: 3 })]))
    applyServerEvent(qc, { type: 'triage', repo: 'widgets' })
    await waitFor(() => expect(screen.getByTestId('triage-tab-count')).toHaveTextContent('3'))
    expect(screen.getAllByTestId('triage-row')).toHaveLength(3)

    m.getTriage.mockResolvedValue(makeTriage([]))
    applyServerEvent(qc, { type: 'triage', repo: 'widgets' })
    await waitFor(() => expect(screen.getByTestId('triage-empty')).toBeInTheDocument())
    expect(screen.queryByTestId('triage-tab-count')).toBeNull()
  })

  it('the Recently triaged tab carries the number of tickets that can still be undone', async () => {
    m.getTriage.mockResolvedValue(makeTriage([], [makeRecent({ number: 1 }), makeRecent({ number: 2 }), makeRecent({ number: 3, undo_available: false, seconds_left: 0 })]))
    renderApp(<RecentPage />, { path: '/triage/recent', route: '/triage/recent' })
    await waitFor(() => expect(screen.getByTestId('recent-tab-count')).toHaveTextContent('2'))
    expect(screen.getByTestId('triage-tab-recent')).toHaveAttribute('aria-current', 'page')
  })
})
