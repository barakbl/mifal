import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeAttention, makeItem } from '@/features/inbox/fixtures'
import { makeList, makeRepo, renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { featuresOn } from '@/test/features'
import { tabBarNav } from './app-nav'
import { MobileTabBar } from './mobile-tab-bar'
import { MoreSheet } from './more-sheet'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn(), getAttention: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  m.listRepos.mockResolvedValue(makeList([makeRepo()], { last_repo: 'widgets' }))
  m.getFeatures.mockResolvedValue(featuresOn())
  m.getAttention.mockResolvedValue(makeAttention([]))
})

describe('MoreSheet', () => {
  const sheetItems = tabBarNav('widgets').sheet!
  const mount = (path: string) => renderApp(<MoreSheet items={sheetItems} pathname={path} tabClass="tab" activeClass="on" />, { path, route: '*' })

  it('opens from the More tab with Triage, Knowledge and Follow-ups first and the "All repos" group last', async () => {
    const user = userEvent.setup()
    mount('/r/widgets')
    await user.click(screen.getByTestId('tab-more'))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getAllByRole('link').map((a) => a.textContent)).toEqual(['Triage', 'Daily', 'Knowledge', 'Follow-ups', 'Workflows', 'Logs', 'Manager', 'Deploy', 'Repo settings', 'Toggles', 'Skills', 'Global settings'])
    expect(within(dialog).getByText('All repos')).toBeInTheDocument()
  })

  it('closes with Escape and returns focus to the tab', async () => {
    const user = userEvent.setup()
    mount('/r/widgets')
    const tab = screen.getByTestId('tab-more')
    await user.click(tab)
    await screen.findByRole('dialog')
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(tab).toHaveFocus())
  })

  it('closes when an item is chosen, and marks the current page', async () => {
    const user = userEvent.setup()
    mount('/r/widgets/logs')
    const tab = screen.getByTestId('tab-more')
    expect(tab).toHaveAttribute('aria-current', 'true')
    await user.click(tab)
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('link', { name: 'Logs' })).toHaveAttribute('aria-current', 'page')
    await user.click(within(dialog).getByRole('link', { name: 'Skills' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('items are at least 44px tall (min-h-11) and the sheet keeps the safe-area inset', async () => {
    const user = userEvent.setup()
    mount('/r/widgets')
    await user.click(screen.getByTestId('tab-more'))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('link', { name: 'Logs' }).className).toContain('min-h-11')
    expect(dialog.className).toContain('safe-area-inset-bottom')
  })
})

describe('MobileTabBar', () => {
  it('in a repo: five tabs, Inbox, Repos, Board, Dashboard, More; the current one is marked', async () => {
    renderApp(<MobileTabBar />, { path: '/r/widgets', route: '/r/:repo/*' })
    const bar = await screen.findByTestId('mobile-tab-bar')
    const tabs = within(bar).getAllByRole('listitem')
    expect(tabs.map((t) => t.textContent)).toEqual(['Inbox', 'Repos', 'Board', 'Dashboard', 'More'])
    expect(screen.getByTestId('tab-board')).toHaveAttribute('aria-current', 'page')
    expect(screen.getByTestId('tab-more')).not.toHaveAttribute('aria-current')
  })

  it('Knowledge is inside More: that tab is highlighted on its page', async () => {
    renderApp(<MobileTabBar />, { path: '/r/widgets/knowledge', route: '/r/:repo/*' })
    expect(await screen.findByTestId('tab-more')).toHaveAttribute('aria-current', 'true')
  })

  it('the Inbox tab carries the attention count and has no badge at 0', async () => {
    renderApp(<MobileTabBar />, { path: '/inbox', route: '*' })
    await screen.findByTestId('tab-inbox')
    await new Promise((r) => setTimeout(r, 30))
    expect(within(screen.getByTestId('tab-inbox')).queryByTestId('nav-badge')).toBeNull()
    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'a' }), makeItem({ id: 'b' })]))
    const { unmount } = renderApp(<MobileTabBar />, { path: '/inbox', route: '*' })
    await waitFor(() => expect(within(screen.getAllByTestId('tab-inbox')[1]).getByTestId('nav-badge')).toHaveTextContent('2'))
    expect(screen.getAllByTestId('tab-inbox')[1]).toHaveAttribute('aria-current', 'page')
    unmount()
  })

  it('highlights More when the page is inside it', async () => {
    renderApp(<MobileTabBar />, { path: '/r/widgets/workflows', route: '/r/:repo/*' })
    expect(await screen.findByTestId('tab-more')).toHaveAttribute('aria-current', 'true')
  })

  it('outside a repo without a last repo: Inbox, Repos, Dashboard, Toggles and More', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo()], { last_repo: null }))
    renderApp(<MobileTabBar />, { path: '/toggles', route: '*' })
    const bar = await screen.findByTestId('mobile-tab-bar')
    expect(within(bar).getAllByRole('listitem').map((t) => t.textContent)).toEqual(['Inbox', 'Repos', 'Dashboard', 'Toggles', 'More'])
    expect(screen.getByTestId('tab-toggles')).toHaveAttribute('aria-current', 'page')
  })
})
