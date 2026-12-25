import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeAttention, makeItem } from '@/features/inbox/fixtures'
import { makeList, makeRepo, renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { RUNTIME } from '@/features/board/fixtures'
import { featuresOn } from '@/test/features'
import { useCommandStore } from '@/app/commands'
import { tabBarNav } from './app-nav'
import { MobileTabBar } from './mobile-tab-bar'
import { MoreSheet } from './more-sheet'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn(), getAttention: vi.fn(), getTriage: vi.fn(), getRuntime: vi.fn(), pauseRuntime: vi.fn(), resumeRuntime: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  m.listRepos.mockResolvedValue(makeList([makeRepo()], { last_repo: 'widgets' }))
  m.getFeatures.mockResolvedValue(featuresOn())
  m.getAttention.mockResolvedValue(makeAttention([]))
  m.getTriage.mockResolvedValue({ untriaged_count: 0, items: [], recent: [] })
})

describe('MoreSheet', () => {
  const sheetItems = tabBarNav('widgets').sheet!
  const mount = (path: string) => renderApp(<MoreSheet items={sheetItems} pathname={path} tabClass="tab" activeClass="on" />, { path, route: '*' })

  it('opens from the More tab with Repos, Daily, Knowledge, Follow-ups, Ideas and Challenger first and the "All repos" group last', async () => {
    const user = userEvent.setup()
    mount('/r/widgets')
    await user.click(screen.getByTestId('tab-more'))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getAllByRole('link').map((a) => a.textContent)).toEqual(['Repos', 'Daily', 'Knowledge', 'Follow-ups', 'Ideas', 'Challenger', 'Workflows', 'Logs', 'Manager', 'Deploy', 'Repo settings', 'Toggles', 'Skills', 'Global settings'])
    expect(within(dialog).getByText('All repos')).toBeInTheDocument()
  })

  it('has a Search item that closes the sheet and opens the command palette', async () => {
    const user = userEvent.setup()
    useCommandStore.getState().setOpen(false)
    mount('/r/widgets')
    await user.click(screen.getByTestId('tab-more'))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Search' }))
    expect(useCommandStore.getState().open).toBe(true)
    await waitFor(() => expect(screen.queryByTestId('more-sheet')).toBeNull())
    useCommandStore.getState().setOpen(false)
  })

  it('shows a dot on the More tab when an item inside has a count, and none otherwise', async () => {
    const { unmount } = renderApp(<MoreSheet items={tabBarNav('widgets', null, 2).sheet!} pathname="/r/widgets" tabClass="tab" activeClass="on" />, { path: '/r/widgets', route: '*' })
    expect(within(screen.getByTestId('tab-more')).getByTestId('more-dot')).toBeInTheDocument()
    unmount()
    mount('/r/widgets')
    expect(within(screen.getByTestId('tab-more')).queryByTestId('more-dot')).toBeNull()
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
    expect(dialog.className).toContain('--safe-bottom')
  })
})

describe('MoreSheet runtime row', () => {
  const sheetItems = tabBarNav('widgets').sheet!
  const mountRepo = (path = '/r/widgets') => renderApp(<MoreSheet items={sheetItems} pathname={path} tabClass="tab" activeClass="on" />, { path, route: '/r/:repo/*' })
  const openSheet = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(screen.getByTestId('tab-more'))
    return screen.findByRole('dialog')
  }

  it('shows the state under Search, at least 44 px tall', async () => {
    m.getRuntime.mockResolvedValue({ ...RUNTIME, running: 2 })
    const user = userEvent.setup()
    mountRepo()
    const dialog = await openSheet(user)
    const row = await within(dialog).findByRole('button', { name: /Runtime/ })
    expect(row).toHaveTextContent('2 active')
    expect(row.className).toContain('min-h-11')
    expect(row).toHaveAttribute('aria-expanded', 'false')
    const names = within(dialog).getAllByRole('button').map((b) => b.getAttribute('data-testid'))
    expect(names.indexOf('sheet-search')).toBeLessThan(names.indexOf('sheet-runtime'))
  })

  it('a tap opens the details inside the sheet; Pause calls the API and the sheet stays open', async () => {
    m.getRuntime.mockResolvedValue(RUNTIME)
    m.pauseRuntime.mockResolvedValue({ ...RUNTIME, state: 'paused' })
    const user = userEvent.setup()
    mountRepo()
    const dialog = await openSheet(user)
    await user.click(await within(dialog).findByTestId('sheet-runtime'))
    expect(within(dialog).getByTestId('sheet-runtime')).toHaveAttribute('aria-expanded', 'true')
    expect(within(dialog).getByTestId('runtime-popover')).toBeInTheDocument()
    await user.click(within(dialog).getByTestId('runtime-toggle'))
    await waitFor(() => expect(m.pauseRuntime).toHaveBeenCalledWith('widgets'))
    await waitFor(() => expect(within(dialog).getByTestId('runtime-summary')).toHaveTextContent('Paused'))
    expect(screen.getByTestId('more-sheet')).toBeInTheDocument()
    m.resumeRuntime.mockResolvedValue(RUNTIME)
    await user.click(within(dialog).getByTestId('runtime-toggle'))
    await waitFor(() => expect(m.resumeRuntime).toHaveBeenCalledWith('widgets'))
    expect(screen.getByTestId('more-sheet')).toBeInTheDocument()
  })

  it('"Setup needed" is a link that closes the sheet', async () => {
    m.getRuntime.mockResolvedValue({ ...RUNTIME, needs_setup: ['no_active_workflow'] })
    const user = userEvent.setup()
    mountRepo()
    const dialog = await openSheet(user)
    const link = await within(dialog).findByRole('link', { name: /Runtime/ })
    expect(link).toHaveAttribute('href', '/r/widgets/workflows')
    await user.click(link)
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('says Offline and does not open when the request fails', async () => {
    m.getRuntime.mockRejectedValue(new Error('down'))
    const user = userEvent.setup()
    mountRepo()
    const dialog = await openSheet(user)
    const row = await within(dialog).findByText('Offline')
    expect(row).toBeInTheDocument()
    expect(within(dialog).queryByRole('button', { name: /Runtime/ })).toBeNull()
  })

  it('has no row outside a repo or for a repo with a missing folder', async () => {
    m.getRuntime.mockResolvedValue(RUNTIME)
    const user = userEvent.setup()
    const { unmount } = renderApp(<MoreSheet items={sheetItems} pathname="/inbox" tabClass="tab" activeClass="on" />, { path: '/inbox', route: '*' })
    let dialog = await openSheet(user)
    expect(within(dialog).queryByTestId('sheet-runtime')).toBeNull()
    unmount()
    m.listRepos.mockResolvedValue(makeList([makeRepo({ state: 'missing' })], { last_repo: 'widgets' }))
    mountRepo()
    dialog = await openSheet(user)
    expect(within(dialog).queryByTestId('sheet-runtime')).toBeNull()
  })
})

describe('MobileTabBar', () => {
  it('in a repo: five tabs, Inbox, Triage, Board, Dashboard, More; the current one is marked', async () => {
    renderApp(<MobileTabBar />, { path: '/r/widgets', route: '/r/:repo/*' })
    const bar = await screen.findByTestId('mobile-tab-bar')
    const tabs = within(bar).getAllByRole('listitem')
    expect(tabs.map((t) => t.textContent)).toEqual(['Inbox', 'Triage', 'Board', 'Dashboard', 'More'])
    expect(screen.getByTestId('tab-board')).toHaveAttribute('aria-current', 'page')
    expect(screen.getByTestId('tab-more')).not.toHaveAttribute('aria-current')
  })

  it('Triage is a tab with its untriaged count and links to the triage page', async () => {
    m.getTriage.mockResolvedValue({ untriaged_count: 3, items: [], recent: [] })
    renderApp(<MobileTabBar />, { path: '/r/widgets', route: '/r/:repo/*' })
    const tab = await screen.findByTestId('tab-triage')
    expect(tab).toHaveAttribute('href', '/triage?repo=widgets')
    await waitFor(() => expect(within(tab).getByTestId('nav-badge')).toHaveTextContent('3'))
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

  it('outside a repo without a last repo: Inbox, Repos, Triage, Dashboard and More', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo()], { last_repo: null }))
    renderApp(<MobileTabBar />, { path: '/toggles', route: '*' })
    const bar = await screen.findByTestId('mobile-tab-bar')
    expect(within(bar).getAllByRole('listitem').map((t) => t.textContent)).toEqual(['Inbox', 'Repos', 'Triage', 'Dashboard', 'More'])
    // Toggles is in the sheet, so More is the current tab on its page
    expect(screen.getByTestId('tab-more')).toHaveAttribute('aria-current', 'true')
  })
})
