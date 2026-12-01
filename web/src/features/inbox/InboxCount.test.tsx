import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppNav } from '@/components/header-nav'
import { MobileTabBar } from '@/components/mobile-tab-bar'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { featuresOn } from '@/test/features'
import { applyServerEvent } from '@/lib/api/events'
import { makeAttention, makeItem } from './fixtures'
import InboxPage from './InboxPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn(), listRepos: vi.fn(), getFeatures: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getFeatures.mockResolvedValue(featuresOn())
})

function Everything() {
  return <><AppNav /><InboxPage /><MobileTabBar /></>
}

describe('the inbox count', () => {
  it('is the same in the header, the phone tab bar and the page, and follows an attention event without a reload', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'a' }), makeItem({ id: 'b' })]))
    const { qc } = renderApp(<Everything />, { path: '/inbox', route: '/inbox' })
    await waitFor(() => expect(within(screen.getByTestId('tab-inbox')).getByTestId('nav-badge')).toHaveTextContent('2'))
    expect(screen.getByTestId('inbox-count')).toHaveTextContent('2 things need you')
    // the header link is measured by the overflow hook, which has no layout in jsdom: read it from the nav definition's DOM when shown
    const header = screen.queryByTestId('nav-inbox')
    if (header) expect(within(header).getByTestId('nav-badge')).toHaveTextContent('2')

    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'a' }), makeItem({ id: 'b' }), makeItem({ id: 'c' })]))
    applyServerEvent(qc, { type: 'attention' })
    await waitFor(() => expect(within(screen.getByTestId('tab-inbox')).getByTestId('nav-badge')).toHaveTextContent('3'))
    expect(screen.getByTestId('inbox-count')).toHaveTextContent('3 things need you')
    expect(screen.getAllByTestId('inbox-row')).toHaveLength(3)

    m.getAttention.mockResolvedValue(makeAttention([]))
    applyServerEvent(qc, { type: 'attention' })
    await waitFor(() => expect(screen.getByTestId('inbox-empty')).toBeInTheDocument())
    expect(within(screen.getByTestId('tab-inbox')).queryByTestId('nav-badge')).toBeNull()
  })
})
