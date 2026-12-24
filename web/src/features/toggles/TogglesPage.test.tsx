import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { featuresOn } from '@/test/features'
import type { FeaturesView, ServiceToggles, ToggleView, TogglesView } from '@/lib/api/types'
import TogglesPage from './TogglesPage'
import { age, cleanupDue } from './lib'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: { listRepos: vi.fn(), getToggles: vi.fn(), setToggle: vi.fn(), getToggleHistory: vi.fn(), putTesters: vi.fn(), refreshMachineIp: vi.fn(), createCleanupTicket: vi.fn(),
      getFeatures: vi.fn(), setFeature: vi.fn(), getFeatureHistory: vi.fn(), createFeatureCleanup: vi.fn(), deleteFeature: vi.fn(), markFeaturesSeen: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const daysAgo = (d: number) => new Date(Date.now() - d * 86_400_000).toISOString()
const toggle = (o: Partial<ToggleView> = {}): ToggleView => ({
  name: 'new-checkout', description: 'Redesigned checkout', state: 'off', ticket: 7, pr: 8,
  created_at: daysAgo(3), changed_at: daysAgo(3), changed_by: 'ann', ...o,
})
const service = (o: Partial<ServiceToggles> = {}): ServiceToggles => ({
  repo: 'shop', name: 'shop', reachable: true, error: null, toggles: [toggle()],
  testers: [{ ip: '127.0.0.1', label: 'this machine' }, { ip: '203.0.113.5', label: 'Ann' }], machine_ip: '127.0.0.1', ...o,
})
const view = (...services: ServiceToggles[]): TogglesView => ({ services })

function renderPage() {
  return renderApp(<TogglesPage />, { path: '/toggles', route: '/toggles' })
}

describe('TogglesPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getFeatures.mockResolvedValue(featuresOn())
    m.markFeaturesSeen.mockResolvedValue({ ...featuresOn(), new: [] })
  })

  it('shows a loading skeleton, then the table', async () => {
    m.getToggles.mockReturnValue(new Promise(() => {}))
    renderPage()
    expect(await screen.findByTestId('toggles-loading')).toBeInTheDocument()
  })

  it('shows a designed empty state when no service has a prod', async () => {
    m.getToggles.mockResolvedValue(view())
    renderPage()
    expect(await screen.findByTestId('toggles-empty')).toHaveTextContent('No services with a prod yet')
  })

  it('shows an error state with a retry', async () => {
    m.getToggles.mockRejectedValueOnce(new Error('boom'))
    renderPage()
    expect(await screen.findByTestId('toggles-error')).toHaveTextContent('boom')
    m.getToggles.mockResolvedValue(view(service()))
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('toggles-list')).toBeInTheDocument()
  })

  it('lists toggles with state, ticket, PR, age and last change', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    renderPage()
    const row = await screen.findByTestId('toggle-row')
    expect(row).toHaveTextContent('new-checkout')
    expect(row).toHaveTextContent('Redesigned checkout')
    expect(within(row).getByTestId('toggle-ticket')).toHaveTextContent('#7')
    expect(within(row).getByTestId('toggle-pr')).toHaveTextContent('PR #8')
    expect(row).toHaveTextContent('3d')
    expect(row).toHaveTextContent('ann')
    expect(screen.getByTestId('toggle-switch-shop-new-checkout')).toHaveAttribute('data-value', 'off')
  })

  it('an unreachable service is a banner and does not hide the others', async () => {
    m.getToggles.mockResolvedValue(view(service(), service({ repo: 'blog', name: 'blog', reachable: false, error: 'cannot reach the service', toggles: [], testers: [] })))
    renderPage()
    expect(await screen.findByTestId('service-unreachable-blog')).toHaveTextContent('cannot reach the service')
    expect(screen.getAllByTestId('toggle-row')).toHaveLength(1)
  })

  it('asks for confirmation before On, and cancel changes nothing', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    renderPage()
    await userEvent.click(await screen.findByTestId('toggle-state-shop-new-checkout-on'))
    expect(await screen.findByTestId('toggle-confirm')).toHaveTextContent('Turn on for everyone?')
    await userEvent.click(screen.getByTestId('toggle-confirm-cancel'))
    expect(m.setToggle).not.toHaveBeenCalled()
  })

  it('confirming On sets the state', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    m.setToggle.mockResolvedValue(toggle({ state: 'on' }))
    renderPage()
    await userEvent.click(await screen.findByTestId('toggle-state-shop-new-checkout-on'))
    await userEvent.click(await screen.findByTestId('toggle-confirm-ok'))
    await waitFor(() => expect(m.setToggle).toHaveBeenCalledWith('shop', 'new-checkout', { state: 'on' }))
    await waitFor(() => expect(toast.success).toHaveBeenCalled())
  })

  it('asks for confirmation before Off too', async () => {
    m.getToggles.mockResolvedValue(view(service({ toggles: [toggle({ state: 'on' })] })))
    m.setToggle.mockResolvedValue(toggle())
    renderPage()
    await userEvent.click(await screen.findByTestId('toggle-state-shop-new-checkout-off'))
    expect(await screen.findByTestId('toggle-confirm')).toHaveTextContent('Turn off for everyone?')
    await userEvent.click(screen.getByTestId('toggle-confirm-ok'))
    await waitFor(() => expect(m.setToggle).toHaveBeenCalledWith('shop', 'new-checkout', { state: 'off' }))
  })

  it('Testers applies without a confirmation', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    m.setToggle.mockResolvedValue(toggle({ state: 'testers' }))
    renderPage()
    await userEvent.click(await screen.findByTestId('toggle-state-shop-new-checkout-testers'))
    await waitFor(() => expect(m.setToggle).toHaveBeenCalledWith('shop', 'new-checkout', { state: 'testers' }))
    expect(screen.queryByTestId('toggle-confirm')).not.toBeInTheDocument()
  })

  it('shows an error toast when the change fails', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    m.setToggle.mockRejectedValue(new Error('HTTP 401'))
    renderPage()
    await userEvent.click(await screen.findByTestId('toggle-state-shop-new-checkout-testers'))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('new-checkout'), expect.objectContaining({ description: 'HTTP 401' })))
  })

  it('filters by service and by state', async () => {
    m.getToggles.mockResolvedValue(view(
      service({ toggles: [toggle({ name: 'a' }), toggle({ name: 'b', state: 'on' })] }),
      service({ repo: 'blog', name: 'blog', toggles: [toggle({ name: 'c' })] }),
    ))
    renderPage()
    expect(await screen.findAllByTestId('toggle-row')).toHaveLength(3)
    await userEvent.selectOptions(screen.getByTestId('toggles-filter-service'), 'blog')
    expect(screen.getAllByTestId('toggle-row')).toHaveLength(1)
    await userEvent.selectOptions(screen.getByTestId('toggles-filter-service'), '')
    await userEvent.selectOptions(screen.getByTestId('toggles-filter-state'), 'on')
    expect(screen.getAllByTestId('toggle-row')).toHaveLength(1)
    await userEvent.selectOptions(screen.getByTestId('toggles-filter-service'), 'blog')
    expect(await screen.findByTestId('toggles-none')).toHaveTextContent('No toggles match')
  })

  it('testers panel marks this machine and saves edits', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    m.putTesters.mockResolvedValue({ testers: [], machine_ip: '127.0.0.1' })
    renderPage()
    const panel = await screen.findByTestId('testers-panel')
    expect(within(panel).getAllByTestId('tester-row')).toHaveLength(2)
    expect(within(panel).getByTestId('tester-machine')).toBeInTheDocument()
    expect(within(panel).getByRole('button', { name: 'Remove 127.0.0.1' })).toBeDisabled()
    await userEvent.type(within(panel).getByTestId('tester-ip'), '198.51.100.9')
    await userEvent.type(within(panel).getByTestId('tester-label'), 'Bob')
    await userEvent.click(within(panel).getByTestId('tester-add'))
    await userEvent.click(within(panel).getByRole('button', { name: 'Remove 203.0.113.5' }))
    await userEvent.click(within(panel).getByTestId('testers-save'))
    await waitFor(() => expect(m.putTesters).toHaveBeenCalledWith('shop', [
      { ip: '127.0.0.1', label: 'this machine' }, { ip: '198.51.100.9', label: 'Bob' },
    ]))
  })

  it.each([
    [{ outcome: 'added', machine_ip: '46.121.1.1', previous_ip: null, label: null }, 'Added 46.121.1.1 as this machine'],
    [{ outcome: 'listed', machine_ip: '46.121.1.1', previous_ip: null, label: 'Barak (owner)' }, 'Already a tester (as "Barak (owner)")'],
    [{ outcome: 'listed', machine_ip: '46.121.1.1', previous_ip: '1.2.3.4', label: 'Barak (owner)' }, 'Already a tester (as "Barak (owner)") · removed stale 1.2.3.4'],
    [{ outcome: 'updated', machine_ip: '5.6.7.8', previous_ip: '1.2.3.4', label: null }, 'Updated: 1.2.3.4 → 5.6.7.8'],
    [{ outcome: 'unchanged', machine_ip: '127.0.0.1', previous_ip: null, label: null }, '127.0.0.1 is already this machine'],
  ])('use my current IP runs the refresh and says what happened (%#)', async (res, text) => {
    m.getToggles.mockResolvedValue(view(service()))
    m.refreshMachineIp.mockResolvedValue({ testers: [], ...res })
    renderPage()
    const panel = await screen.findByTestId('testers-panel')
    await userEvent.click(within(panel).getByTestId('tester-use-my-ip'))
    expect(await within(panel).findByTestId('tester-machine-result')).toHaveTextContent(text)
    expect(m.refreshMachineIp).toHaveBeenCalledWith('shop')
  })

  it('the result line goes away when the rows are edited', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    m.refreshMachineIp.mockResolvedValue({ testers: [], outcome: 'unchanged', machine_ip: '127.0.0.1', previous_ip: null, label: null })
    renderPage()
    const panel = await screen.findByTestId('testers-panel')
    await userEvent.click(within(panel).getByTestId('tester-use-my-ip'))
    await within(panel).findByTestId('tester-machine-result')
    await userEvent.type(within(panel).getByTestId('tester-ip'), '198.51.100.9')
    await userEvent.click(within(panel).getByTestId('tester-add'))
    expect(within(panel).queryByTestId('tester-machine-result')).toBeNull()
  })

  it('use my current IP is pending while the call runs', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    m.refreshMachineIp.mockReturnValue(new Promise(() => {}))
    renderPage()
    const panel = await screen.findByTestId('testers-panel')
    await userEvent.click(within(panel).getByTestId('tester-use-my-ip'))
    await waitFor(() => expect(within(panel).getByTestId('tester-use-my-ip')).toBeDisabled())
    expect(within(panel).getByTestId('tester-use-my-ip')).toHaveTextContent('Checking…')
  })

  it('use my current IP shows the error when the service fails', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    m.refreshMachineIp.mockRejectedValue(new Error('cannot reach the service'))
    renderPage()
    const panel = await screen.findByTestId('testers-panel')
    await userEvent.click(within(panel).getByTestId('tester-use-my-ip'))
    expect(await within(panel).findByRole('alert')).toHaveTextContent('cannot reach the service')
    expect(toast.error).toHaveBeenCalled()
  })

  it('use my current IP is disabled while there are unsaved rows, which stay', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    renderPage()
    const panel = await screen.findByTestId('testers-panel')
    await userEvent.type(within(panel).getByTestId('tester-ip'), '198.51.100.9')
    await userEvent.click(within(panel).getByTestId('tester-add'))
    expect(within(panel).getByTestId('tester-use-my-ip')).toBeDisabled()
    expect(within(panel).getAllByTestId('tester-row')).toHaveLength(3)
    expect(panel).not.toHaveTextContent('before each verify')
  })

  it('rejects an invalid or duplicate IP in the testers panel', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    renderPage()
    const panel = await screen.findByTestId('testers-panel')
    await userEvent.type(within(panel).getByTestId('tester-ip'), 'not an ip')
    expect(within(panel).getByTestId('tester-add')).toBeDisabled()
    await userEvent.clear(within(panel).getByTestId('tester-ip'))
    await userEvent.type(within(panel).getByTestId('tester-ip'), '203.0.113.5')
    expect(within(panel).getByTestId('tester-add')).toBeDisabled()
  })

  it('opens the history drawer', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    m.getToggleHistory.mockResolvedValue([
      { at: daysAgo(1), by: 'ann', from_state: 'testers', to_state: 'on', description: '' },
      { at: daysAgo(3), by: 'mifal', from_state: null, to_state: 'off', description: '' },
    ])
    renderPage()
    await userEvent.click(await screen.findByTestId('toggle-history-shop-new-checkout'))
    const entries = await screen.findAllByTestId('history-entry')
    expect(entries[0]).toHaveTextContent('Testers → On')
    expect(entries[1]).toHaveTextContent('Created as Off')
    expect(m.getToggleHistory).toHaveBeenCalledWith('shop', 'new-checkout')
  })

  it('offers a cleanup ticket only for toggles On for 14 days or more', async () => {
    m.getToggles.mockResolvedValue(view(service({
      toggles: [
        toggle({ name: 'old', state: 'on', changed_at: daysAgo(20) }),
        toggle({ name: 'fresh', state: 'on', changed_at: daysAgo(2) }),
        toggle({ name: 'idle', state: 'off', changed_at: daysAgo(40) }),
      ],
    })))
    m.createCleanupTicket.mockResolvedValue({ number: 99, url: 'https://github.com/x/y/issues/99' })
    renderPage()
    await screen.findByTestId('toggles-list')
    expect(screen.getAllByRole('button', { name: /cleanup ticket/i })).toHaveLength(1)
    await userEvent.click(screen.getByTestId('toggle-cleanup-shop-old'))
    await waitFor(() => expect(m.createCleanupTicket).toHaveBeenCalledWith('shop', 'old'))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Created ticket #99', expect.anything()))
  })

  it('lists orphan ticket specs and opens the cleanup ticket of an On toggle', async () => {
    m.getToggles.mockResolvedValue(view(service({
      toggles: [toggle({ name: 'old', ticket: 5, state: 'on', changed_at: daysAgo(20) })],
      ticket_specs: [5, 9],
      orphan_specs: [{ ticket: 5, toggle: 'old', reason: 'on-14d' }, { ticket: 9, toggle: null, reason: 'no-toggle' }],
    })))
    m.createCleanupTicket.mockResolvedValue({ number: 99, url: 'https://github.com/x/y/issues/99' })
    renderPage()
    const box = await screen.findByTestId('orphan-specs-shop')
    expect(box).toHaveTextContent('smoke/tickets/5.spec.ts')
    expect(box).toHaveTextContent('smoke/tickets/9.spec.ts')
    expect(screen.queryByTestId('orphan-cleanup-shop-9')).toBeNull()
    await userEvent.click(screen.getByTestId('orphan-cleanup-shop-5'))
    await waitFor(() => expect(m.createCleanupTicket).toHaveBeenCalledWith('shop', 'old'))
    expect(await screen.findByTestId('orphan-ticket-shop-5')).toHaveAttribute('href', 'https://github.com/x/y/issues/99')
  })

  it('words the days from the service and hints at what to do with a spec whose toggle is gone', async () => {
    m.getToggles.mockResolvedValue(view(service({
      cleanup_after_days: 21, toggles: [toggle({ name: 'old', ticket: 5, state: 'on', changed_at: daysAgo(30) })],
      orphan_specs: [{ ticket: 5, toggle: 'old', reason: 'on-14d' }, { ticket: 9, toggle: null, reason: 'no-toggle' }],
    })))
    renderPage()
    const box = await screen.findByTestId('orphan-specs-shop')
    expect(box).toHaveTextContent('more than 21 days')
    expect(box).not.toHaveTextContent('14 days')
    expect(screen.getAllByTestId('orphan-no-toggle-hint')).toHaveLength(1)
    expect(screen.getByTestId('orphan-no-toggle-hint')).toHaveTextContent('Move it into smoke/flows/ or delete it')
  })

  it('counts the orphans near the filters and puts them above the table; a down service says why it has none', async () => {
    m.getToggles.mockResolvedValue(view(
      service({ orphan_specs: [{ ticket: 9, toggle: null, reason: 'no-toggle' }, { ticket: 10, toggle: null, reason: 'no-toggle' }] }),
      service({ repo: 'blog', name: 'blog', reachable: false, error: 'down', toggles: [], testers: [] }),
    ))
    renderPage()
    expect(await screen.findByTestId('orphan-count')).toHaveTextContent('2 orphan smoke tests')
    const orphans = screen.getByTestId('orphans')
    const list = screen.getByTestId('toggles-list')
    expect(orphans.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByTestId('service-unreachable-orphans-blog')).toHaveTextContent('can’t be listed while it is down')
  })

  it('shows no orphan list without orphans', async () => {
    m.getToggles.mockResolvedValue(view(service()))
    renderPage()
    await screen.findByTestId('toggles-list')
    expect(screen.queryByTestId('orphan-specs-shop')).toBeNull()
    expect(screen.queryByTestId('orphan-count')).toBeNull()
  })
})

describe('mifal (this server)', () => {
  const GROUPED = 'mifal-156-followups-grouped'
  const withAge = (name: string, days: number, over: Partial<FeaturesView['toggles'][number]> = {}): FeaturesView => {
    const v = featuresOn(name)
    return { ...v, toggles: v.toggles.map((t) => (t.name === name ? { ...t, changed_at: daysAgo(days), ...over } : t)) }
  }

  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getFeatures.mockResolvedValue(featuresOn())
    m.markFeaturesSeen.mockResolvedValue(featuresOn())
    m.getToggles.mockResolvedValue(view())
  })

  it('is the first section, there even when no service has a prod, without a testers state', async () => {
    renderPage()
    const section = await screen.findByTestId('toggles-mifal')
    expect(section).toHaveTextContent('mifal (this server)')
    expect(await within(section).findAllByTestId('feature-row')).toHaveLength(9)
    expect(await screen.findByTestId('toggles-empty')).toBeInTheDocument() // the services below say so on their own
    expect(section.compareDocumentPosition(screen.getByTestId('toggles-empty')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    const row = within(section).getAllByTestId('feature-row')[4]
    expect(row).toHaveTextContent(GROUPED)
    expect(row).toHaveTextContent(`${GROUPED} description`)
    expect(within(row).getByTestId('toggle-ticket')).toHaveTextContent('#156')
    expect(within(row).getByTestId('toggle-ticket')).toHaveAttribute('href', 'https://github.com/barakbl/mifal/issues/156')
    expect(within(row).queryByRole('radio', { name: 'Testers' })).toBeNull()
    expect(within(row).getAllByRole('radio').map((r) => r.textContent)).toEqual(['Off', 'On'])
  })

  it('is reachable while the services fail to load', async () => {
    m.getToggles.mockRejectedValue(new Error('boom'))
    renderPage()
    expect(await screen.findByTestId('toggles-error')).toBeInTheDocument()
    expect(await screen.findAllByTestId('feature-row')).toHaveLength(9)
  })

  it('switches a toggle at once through the features API', async () => {
    m.setFeature.mockResolvedValue({})
    renderPage()
    await userEvent.click(await screen.findByTestId(`toggle-state-@mifal-${GROUPED}-on`))
    await waitFor(() => expect(m.setFeature).toHaveBeenCalledWith(GROUPED, { state: 'on' }))
    expect(screen.queryByTestId('toggle-confirm')).toBeNull()
    expect(m.setToggle).not.toHaveBeenCalled()
  })

  it('opens the history drawer from the features API', async () => {
    m.getFeatureHistory.mockResolvedValue([{ at: daysAgo(1), by: 'migration', from_state: null, to_state: 'on', description: 'migrated from the setting `followups_grouped`' }])
    renderPage()
    await userEvent.click(await screen.findByTestId(`toggle-history-@mifal-${GROUPED}`))
    expect(await screen.findByTestId('history-entry')).toHaveTextContent('Created as On')
    expect(m.getFeatureHistory).toHaveBeenCalledWith(GROUPED)
    expect(m.getToggleHistory).not.toHaveBeenCalled()
  })

  it('offers the cleanup ticket after 14 days On and opens it', async () => {
    m.getFeatures.mockResolvedValue(withAge(GROUPED, 20))
    m.createFeatureCleanup.mockResolvedValue({ number: 77, url: 'https://github.com/x/y/issues/77' })
    renderPage()
    await screen.findAllByTestId('feature-row')
    expect(screen.getAllByRole('button', { name: /cleanup ticket/i })).toHaveLength(1)
    await userEvent.click(screen.getByTestId(`toggle-cleanup-@mifal-${GROUPED}`))
    await waitFor(() => expect(m.createFeatureCleanup).toHaveBeenCalledWith(GROUPED))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Created ticket #77', expect.anything()))
  })

  it('no cleanup ticket before 14 days', async () => {
    m.getFeatures.mockResolvedValue(withAge(GROUPED, 3))
    renderPage()
    await screen.findAllByTestId('feature-row')
    expect(screen.queryByRole('button', { name: /cleanup ticket/i })).toBeNull()
  })

  it('lists what is new, marks it seen, and badges removed-from-code toggles with a Delete', async () => {
    const v = withAge(GROUPED, 1)
    v.new = [GROUPED]
    v.toggles.push({ ...v.toggles[0], name: 'mifal-1-gone', declared: false })
    m.getFeatures.mockResolvedValue(v)
    m.markFeaturesSeen.mockResolvedValue({ ...v, new: [] })
    m.deleteFeature.mockResolvedValue(undefined)
    renderPage()
    const fresh = await screen.findByTestId('toggles-new')
    expect(fresh).toHaveTextContent('New')
    expect(fresh).toHaveTextContent(GROUPED)
    await waitFor(() => expect(m.markFeaturesSeen).toHaveBeenCalledTimes(1))
    expect(screen.getByTestId('toggle-new-badge')).toBeInTheDocument()
    expect(screen.getByTestId('toggle-removed-badge')).toHaveTextContent('Removed from code')
    await userEvent.click(screen.getByTestId('toggle-delete-@mifal-mifal-1-gone'))
    expect(m.deleteFeature).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByTestId('toggle-delete-ok'))
    await waitFor(() => expect(m.deleteFeature).toHaveBeenCalledWith('mifal-1-gone'))
  })

  it('does not mark anything seen when nothing is new', async () => {
    renderPage()
    await screen.findAllByTestId('feature-row')
    expect(screen.queryByTestId('toggles-new')).toBeNull()
    expect(m.markFeaturesSeen).not.toHaveBeenCalled()
  })
})

describe('toggle helpers', () => {
  it('cleanupDue is true from 14 days of On', () => {
    expect(cleanupDue(toggle({ state: 'on', changed_at: daysAgo(14.1) }))).toBe(true)
    expect(cleanupDue(toggle({ state: 'on', changed_at: daysAgo(13) }))).toBe(false)
    expect(cleanupDue(toggle({ state: 'testers', changed_at: daysAgo(30) }))).toBe(false)
  })
  it('age is compact', () => {
    const now = Date.now()
    expect(age(new Date(now - 5 * 86_400_000).toISOString(), now)).toBe('5d')
    expect(age(new Date(now - 3 * 3600_000).toISOString(), now)).toBe('3h')
    expect(age('nope')).toBe('–')
  })
})
