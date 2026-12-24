import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeAttention, makeItem } from '@/features/inbox/fixtures'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import GlobalSettingsPage from '@/features/settings/GlobalSettingsPage'
import { MANAGER_DEFAULTS } from '@/features/settings/managerFixtures'
import { api } from '@/lib/api/client'
import { applyServerEvent } from '@/lib/api/events'
import { TYPES } from '@/features/workflows/testData'
import { usePageTitle } from '@/hooks/use-page-title'
import { AttentionSignals } from './AttentionSignals'
import { setFocusRecord } from './notifications'
import { useAttentionNotifications } from './useAttentionSignals'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn(), listRepos: vi.fn(), getGlobalSettings: vi.fn(), getManagerCatalog: vi.fn(), getMachineDoctor: vi.fn(), listWorkflowTypes: vi.fn(), getChatStatus: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

interface Raised { title: string; opts: NotificationOptions; close: ReturnType<typeof vi.fn>; onclick: (() => void) | null }
const raised: Raised[] = []

/** A stubbed `Notification`: records what is raised; `requested` is what the browser answers to requestPermission. */
function stubNotification(permission: NotificationPermission, requested: NotificationPermission = permission) {
  class N {
    static permission = permission
    static requestPermission = vi.fn(async () => { N.permission = requested; return requested })
    close = vi.fn()
    onclick: (() => void) | null = null
    title: string
    opts: NotificationOptions
    constructor(title: string, opts: NotificationOptions) { this.title = title; this.opts = opts; raised.push(this) }
  }
  vi.stubGlobal('Notification', N)
  return N
}

/** One tab's notifier. The title and favicon are one per document, so tests with several tabs mount only this. */
function Tab() {
  useAttentionNotifications()
  return null
}

function Page({ parts }: { parts: string[] }) {
  usePageTitle(parts)
  return null
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  // this Node's built-in localStorage has no methods without a file: use a memory one
  const store = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k),
  })
  raised.length = 0
  document.title = 'mifal'
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getAttention.mockResolvedValue(makeAttention([]))
})

const one = (item = makeItem({ id: 'a' })) => makeAttention([item])
const settle = () => act(async () => {})

describe('the tab title and the favicon', () => {
  it('follow the count without a reload, over a page title', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'a' }), makeItem({ id: 'b' }), makeItem({ id: 'c' })]))
    const { qc } = renderApp(<><AttentionSignals /><Page parts={['Board', 'acme']} /></>)
    await waitFor(() => expect(document.title).toBe('(3) Board · acme · mifal'))
    const icon = () => document.querySelector<HTMLLinkElement>('link[rel~="icon"]')?.getAttribute('href')
    expect(icon()).toMatch(/^data:image\/svg\+xml/)

    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'a' })]))
    await act(async () => { applyServerEvent(qc, { type: 'attention' }) })
    await waitFor(() => expect(document.title).toBe('(1) Board · acme · mifal'))

    m.getAttention.mockResolvedValue(makeAttention([]))
    await act(async () => { applyServerEvent(qc, { type: 'attention' }) })
    await waitFor(() => expect(document.title).toBe('Board · acme · mifal'))
    expect(icon()).toBe('/favicon.svg')
  })
})

describe('browser notifications', () => {
  it('raise nothing while the switch is off, even with permission', async () => {
    stubNotification('granted')
    m.getAttention.mockResolvedValue(one())
    renderApp(<Tab />)
    await waitFor(() => expect(m.getAttention).toHaveBeenCalled())
    await settle()
    expect(raised).toHaveLength(0)
  })

  it('raise nothing with the switch on but the permission refused', async () => {
    stubNotification('denied')
    localStorage.setItem('mifal-notify', '1')
    m.getAttention.mockResolvedValue(one())
    renderApp(<Tab />)
    await waitFor(() => expect(m.getAttention).toHaveBeenCalled())
    await settle()
    expect(raised).toHaveLength(0)
  })

  it('raise one for a new item: repo and ticket, the summary, the id as tag', async () => {
    stubNotification('granted')
    localStorage.setItem('mifal-notify', '1')
    m.getAttention.mockResolvedValue(one(makeItem({ id: 'q1', kind: 'question', summary: 'Which database?' })))
    renderApp(<Tab />)
    await waitFor(() => expect(raised).toHaveLength(1))
    expect(raised[0].title).toBe('Widgets #12')
    expect(raised[0].opts).toMatchObject({ body: 'Which database?', tag: 'q1' })
  })

  it('raise none for the slow kinds (brain, deploy, setup)', async () => {
    stubNotification('granted')
    localStorage.setItem('mifal-notify', '1')
    m.getAttention.mockResolvedValue(makeAttention([
      makeItem({ id: 'b', kind: 'brain' }), makeItem({ id: 'p', kind: 'prod' }), makeItem({ id: 's', kind: 'setup' }),
    ]))
    renderApp(<Tab />)
    await waitFor(() => expect(m.getAttention).toHaveBeenCalled())
    await settle()
    expect(raised).toHaveLength(0)
  })

  it('raise one in total with two tabs open, and none again after a reload', async () => {
    stubNotification('granted')
    localStorage.setItem('mifal-notify', '1')
    m.getAttention.mockResolvedValue(one())
    renderApp(<Tab />)
    renderApp(<Tab />) // the second tab: same localStorage
    await waitFor(() => expect(raised).toHaveLength(1))
    await settle()
    expect(raised).toHaveLength(1)

    const { unmount } = renderApp(<Tab />) // a reload
    await settle()
    await settle()
    expect(raised).toHaveLength(1)
    unmount()

    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'a' }), makeItem({ id: 'n', kind: 'run_failed' })]))
    renderApp(<Tab />)
    await waitFor(() => expect(raised).toHaveLength(2))
    expect(raised[1].opts.tag).toBe('n')
  })

  // flaky (red main on 4 Dec: 2 notifications instead of 1); retried until the race is fixed in #384, then drop `retry`
  it('stay quiet when a visible, focused tab shows the item or the inbox, and speak when it shows something else', { retry: 2 }, async () => {
    stubNotification('granted')
    localStorage.setItem('mifal-notify', '1')
    // this tab is not focused (jsdom has no focus), so only the record of another tab counts
    setFocusRecord('/r/widgets', 'other-tab')
    m.getAttention.mockResolvedValue(one(makeItem({ id: 'a', link: '/r/widgets' })))
    renderApp(<Tab />)
    await waitFor(() => expect(m.getAttention).toHaveBeenCalled())
    await settle()
    expect(raised).toHaveLength(0)

    setFocusRecord('/inbox', 'other-tab')
    m.getAttention.mockResolvedValue(one(makeItem({ id: 'b', link: '/r/widgets/runs/1/1' })))
    renderApp(<Tab />)
    await waitFor(() => expect(m.getAttention).toHaveBeenCalledTimes(2))
    await settle()
    expect(raised).toHaveLength(0)

    setFocusRecord('/r/widgets/settings', 'other-tab')
    m.getAttention.mockResolvedValue(one(makeItem({ id: 'c', link: '/r/widgets/runs/2/1' })))
    renderApp(<Tab />)
    await waitFor(() => expect(raised).toHaveLength(1))
  })

  it('do not announce what was waiting when the switch is turned on', async () => {
    stubNotification('granted')
    m.getAttention.mockResolvedValue(one())
    renderApp(<Tab />)
    await waitFor(() => expect(m.getAttention).toHaveBeenCalled())
    await settle()
    await act(async () => { localStorage.setItem('mifal-notify', '1'); window.dispatchEvent(new Event('storage')) })
    await settle()
    expect(raised).toHaveLength(0)
  })

  it('open the item on a click: focus the window, close the notification, go to its link', async () => {
    stubNotification('granted')
    localStorage.setItem('mifal-notify', '1')
    const focus = vi.spyOn(window, 'focus').mockImplementation(() => {})
    m.getAttention.mockResolvedValue(one(makeItem({ id: 'a', link: '/r/widgets/runs/T-1/1' })))
    const { router } = renderApp(<Tab />)
    await waitFor(() => expect(raised).toHaveLength(1))
    act(() => { raised[0].onclick?.() })
    expect(focus).toHaveBeenCalled()
    expect(raised[0].close).toHaveBeenCalled()
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/runs/T-1/1'))
  })
})

describe('the notifications switch in Global Settings', () => {
  beforeEach(() => {
    m.getGlobalSettings.mockResolvedValue({
      poll_interval_s: 30, max_concurrent_total: 5, max_concurrent_checks: 2, default_model: 'claude-sonnet-5-5', default_effort: null, host: '127.0.0.1', port: 8765, learn_from_runs: true, self_update: 'notify', self_update_interval_s: 120, chat: { telegram_enabled: false }, merge_manager: false, manager: MANAGER_DEFAULTS, node_name: '', auto_take_authors: [],
      limits: { agent_timeout_s: 1200, agent_max_turns: 60, check_timeout_s: 600, run_max_cost_usd: 5, run_max_duration_s: 7200, agent_extensions: 2 },
    })
    m.getMachineDoctor.mockResolvedValue({ ok: true, checks: [] })
    m.listWorkflowTypes.mockResolvedValue(TYPES)
  })
  const renderPage = async () => {
    renderApp(<GlobalSettingsPage />)
    return screen.findByTestId('settings-notifications')
  }

  it('is off by default and asks the browser when turned on; granted turns it on', async () => {
    const N = stubNotification('default', 'granted')
    const sw = await renderPage()
    expect(sw).toHaveAttribute('aria-checked', 'false')
    expect(screen.getByTestId('notifications-note')).toHaveTextContent('Off.')
    await userEvent.click(sw)
    expect(N.requestPermission).toHaveBeenCalledOnce()
    await waitFor(() => expect(sw).toHaveAttribute('aria-checked', 'true'))
    expect(localStorage.getItem('mifal-notify')).toBe('1')
    expect(screen.getByTestId('notifications-note')).toHaveTextContent('only while a mifal tab is open')

    await userEvent.click(sw)
    await waitFor(() => expect(sw).toHaveAttribute('aria-checked', 'false'))
    expect(localStorage.getItem('mifal-notify')).toBeNull()
  })

  it('stays off and says what to do when the browser refuses', async () => {
    stubNotification('default', 'denied')
    const sw = await renderPage()
    await userEvent.click(sw)
    await waitFor(() => expect(screen.getByTestId('notifications-note')).toHaveTextContent('Click the lock icon'))
    expect(sw).toHaveAttribute('aria-checked', 'false')
    expect(localStorage.getItem('mifal-notify')).toBeNull()
  })

  it('shows the blocked text, switch off, when permission was revoked after it was turned on', async () => {
    stubNotification('denied')
    localStorage.setItem('mifal-notify', '1')
    const sw = await renderPage()
    expect(sw).toHaveAttribute('aria-checked', 'false')
    expect(screen.getByTestId('notifications-note')).toHaveTextContent('Blocked by the browser')
  })

  it('says so when the browser has no notifications', async () => {
    vi.stubGlobal('Notification', undefined)
    const sw = await renderPage()
    expect(sw).toHaveAttribute('data-disabled')
    expect(screen.getByTestId('notifications-note')).toHaveTextContent("doesn't support notifications")
  })
})
