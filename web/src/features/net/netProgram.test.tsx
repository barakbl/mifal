import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { ChildTicket, NetLoopState, NetView, SurfaceDetail } from '@/lib/api/types'
import { NetCardBody } from './NetCardBody'
import SurfaceMapPage from './SurfaceMapPage'
import SurveyPage from './SurveyPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getNet: vi.fn(), getNetLoop: vi.fn(), getNetSurface: vi.fn(), addNetCheck: vi.fn(), closeNet: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const net = (over: Partial<NetView> = {}): NetView => ({
  issue: 7, state: 'approved', scope: 'repo', paths: [], area: '', harness_issue: 8,
  survey: {
    summary: '', languages: [], surfaces: [], counts: {}, outside_services: [], harness: null,
    targets: { surface: 100, reach: 90, mutation: 80 }, plateau_rounds: 2, budget_usd: 12, allowed_differences: [], reason: '',
  },
  check_folders: [], ...over,
})
const none = { surface: null, reach: null, mutation: null }
const child = (over: Partial<ChildTicket> = {}): ChildTicket => ({ issue: 9, kind: 'scenario', targets: ['a'], status: 'open', pr: null, cost_usd: 0.5, round: 1, ...over })
const loop = (over: Partial<NetLoopState> = {}): NetLoopState => ({
  issue: 7, stop: { state: 'running', reason: '' }, gauges: none, rounds: [], children: [], spent_usd: 0, paused_reason: null,
  bugs: [], dead_code: [], survivors: [], weak: [], uncovered: [], unavailable: {}, round_open: false, check_step: null, user_paused: false, next_step: '', measuring: false, missing: [], programs: [], measured_on: '', result_sent: false, ...over,
})
const rounds = [
  { n: 1, scenarios_added: 4, gauges: { surface: 40, reach: 55, mutation: null }, delta: { surface: 40, reach: 55, mutation: null }, cost_usd: 2, at: '' },
  { n: 2, scenarios_added: 3, gauges: { surface: 60, reach: 70, mutation: null }, delta: { surface: 20, reach: 15, mutation: null }, cost_usd: 1.5, at: '' },
]

const renderPage = () => renderApp(<SurveyPage />, { path: '/r/widgets/net/7', route: '/r/:repo/net/:issue' })

describe('the net program page', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks(); m.getNet.mockResolvedValue(net()) })

  it('says it is building the harness (R8)', async () => {
    m.getNetLoop.mockResolvedValue(loop({ stop: { state: 'building_harness', reason: 'Waiting for the harness ticket #8.' }, children: [child({ issue: 8, kind: 'harness' })] }))
    renderPage()
    expect(await screen.findByTestId('net-state-building_harness')).toHaveTextContent('Waiting for the harness ticket #8.')
    expect(screen.getByTestId('net-rounds-empty')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Coverage gauges' })).toHaveAttribute('data-action', 'nav')
  })

  it('shows a net closed mid-round as closed, with nothing still running', async () => {
    m.getNet.mockResolvedValue(net({ state: 'closed' }))
    m.getNetLoop.mockResolvedValue(loop({ stop: { state: 'running', reason: '' }, children: [child({ status: 'in_progress' })] }))
    renderPage()
    const banner = await screen.findByTestId('net-state-closed')
    expect(banner).toHaveTextContent('Closed')
    expect(banner).toHaveTextContent('closed before it finished')
    expect(screen.queryByTestId('net-state-running')).toBeNull()
    expect(banner).not.toHaveTextContent('in flight')
    expect(banner.querySelector('.animate-spin')).toBeNull()
  })

  it('shows a round in flight with gauges, deltas and rounds (R9, R29, R31)', async () => {
    m.getNetLoop.mockResolvedValue(loop({
      gauges: { surface: 60, reach: 70, mutation: null }, rounds, spent_usd: 3.5, unavailable: { mutation: 'no mutation adapter for go' },
      children: [child({ issue: 10, status: 'in_progress' }), child({ issue: 9, status: 'merged', pr: 31 })],
    }))
    renderPage()
    expect(await screen.findByTestId('net-state-running')).toHaveTextContent('1 ticket in flight in round 3')
    expect(screen.getByTestId('gauge-surface-value')).toHaveTextContent('60%')
    expect(screen.getByTestId('gauge-surface-delta')).toHaveTextContent('+20')
    expect(screen.getByTestId('gauge-mutation-why')).toHaveTextContent('Not available: no mutation adapter for go')
    expect(screen.getByTestId('gauge-mutation-value')).toHaveTextContent('—')
    expect(within(screen.getByTestId('round-2')).getByText('$1.50')).toBeInTheDocument()
    expect(screen.getByTestId('net-spent')).toHaveTextContent('Spent $3.50')
    expect(screen.getByTestId('net-plateau-rule')).toHaveTextContent('2 rounds in a row')
    expect(screen.queryByTestId('net-report')).toBeNull()
  })

  it('lists the harness first, with status and PR (R32)', async () => {
    m.getNetLoop.mockResolvedValue(loop({ children: [child({ issue: 9, pr: 31, status: 'merged' }), child({ issue: 12, kind: 'harness', status: 'merged' })] }))
    renderPage()
    const items = await screen.findAllByTestId(/^child-/)
    expect(items.map((i) => i.getAttribute('data-testid'))).toEqual(['child-12', 'child-9'])
    expect(items[1]).toHaveTextContent('PR #31')
    expect(items[1]).toHaveTextContent('Merged')
  })

  it.each([
    ['queued', 'waiting for a run slot'],
    ['usage_limit', 'usage limit is in effect'],
  ] as const)('says why it is paused: %s (R10)', async (reason, text) => {
    m.getNetLoop.mockResolvedValue(loop({ stop: { state: 'paused', reason: '' }, paused_reason: reason }))
    renderPage()
    expect(await screen.findByTestId('net-state-paused')).toHaveTextContent(text)
  })

  it.each([
    ['targets_met', 'Targets met'],
    ['plateau', 'Stopped on a plateau'],
    ['budget', 'Stopped on the budget'],
  ] as const)('ends with a final report when %s (R11, R12, R13)', async (state, title) => {
    m.getNetLoop.mockResolvedValue(loop({ stop: { state, reason: '' }, rounds, uncovered: ['http_route:/x (missing)'], spent_usd: 12 }))
    renderPage()
    expect(await screen.findByTestId(`net-state-${state}`)).toHaveTextContent(title)
    expect(screen.getByTestId('net-uncovered')).toHaveTextContent('http_route:/x (missing)')
  })

  it('adds the check once and then shows what changed (final report)', async () => {
    m.getNetLoop.mockResolvedValue(loop({ stop: { state: 'targets_met', reason: '' } }))
    m.addNetCheck.mockResolvedValue(loop({ stop: { state: 'targets_met', reason: '' }, check_step: ['Dev: v2 (active) checks the safety net'] }))
    renderPage()
    await userEvent.click(await screen.findByTestId('net-add-check'))
    expect(m.addNetCheck).toHaveBeenCalledTimes(1)
    expect(m.addNetCheck).toHaveBeenCalledWith('widgets', 7)
    expect(await screen.findByTestId('net-check-ticket')).toHaveTextContent('Safety net check added to the dev workflow (Dev v2)')
    expect(screen.queryByTestId('net-add-check')).toBeNull()
  })

  it('shows a check already added without the button', async () => {
    m.getNetLoop.mockResolvedValue(loop({ stop: { state: 'plateau', reason: '' }, check_step: ['Dev: v2 (active) checks the safety net'] }))
    renderPage()
    expect(await screen.findByTestId('net-check-ticket')).toBeInTheDocument()
  })

  it('shows an error with a retry', async () => {
    m.getNetLoop.mockRejectedValue(new Error('boom'))
    renderPage()
    expect(await screen.findByTestId('net-error')).toHaveTextContent('boom')
  })
})

const item = (over: Partial<SurfaceDetail>): SurfaceDetail => ({
  id: 'http_route:/a', kind: 'http_route', name: '/a', area: 'app/api', status: 'covered', scenarios: [], reach: [], survivors: [], ...over,
})
const renderMap = () => renderApp(<SurfaceMapPage />, { path: '/r/widgets/net/7/surface', route: '/r/:repo/net/:issue/surface' })

describe('the surface map', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks() })

  it('groups items by area, filters them, and opens the detail of a weak item (R14, R15, R16)', async () => {
    m.getNetSurface.mockResolvedValue({
      items: [
        item({ scenarios: ['e2e/net/a.spec.ts'] }),
        item({
          id: 'http_route:/w', name: '/w', status: 'weak', area: 'app/other', scenarios: ['e2e/net/w.spec.ts'], reach: ['app/other/w.py'],
          survivors: [{ file: 'app/other/w.py', line: 4, kind: 'flip_condition', before: 'x == 1', after: 'x != 1', reached_by: ['http_route:/w'], killed: false }],
        }),
        item({ id: 'cli_command:run', kind: 'cli_command', name: 'run', status: 'missing', area: 'app/cli' }),
      ],
    })
    renderMap()
    expect(await screen.findByTestId('surface-map')).toBeInTheDocument()
    expect(screen.getByTestId('surface-legend')).toHaveTextContent('3 items')
    expect(screen.getByTestId('area-app/api')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('filter-status-missing'))
    expect(screen.queryByTestId('surface-cell-http_route:/a')).toBeNull()
    expect(screen.getByTestId('surface-cell-cli_command:run')).toHaveAttribute('data-status', 'missing')
    await userEvent.click(screen.getByTestId('filter-status-all'))
    await userEvent.click(screen.getByTestId('filter-kind-cli_command'))
    expect(screen.queryByTestId('surface-cell-http_route:/w')).toBeNull()
    await userEvent.click(screen.getByTestId('filter-kind-all'))
    await userEvent.click(screen.getByTestId('surface-cell-http_route:/w'))
    const detail = await screen.findByTestId('surface-detail')
    expect(within(detail).getByTestId('surface-weak-note')).toBeInTheDocument()
    expect(within(detail).getByTestId('surface-scenarios')).toHaveTextContent('e2e/net/w.spec.ts')
    expect(within(detail).getByTestId('surface-survivor')).toHaveTextContent('app/other/w.py:4')
    expect(within(detail).getByTestId('surface-survivor')).toHaveTextContent('x != 1')
  })

  it('handles many items', async () => {
    m.getNetSurface.mockResolvedValue({ items: Array.from({ length: 300 }, (_, i) => item({ id: `http_route:/r${i}`, name: `/r${i}`, status: i % 3 ? 'covered' : 'missing' })) })
    renderMap()
    expect(await screen.findByTestId('surface-legend')).toHaveTextContent('300 items')
    expect(screen.getAllByTestId(/^surface-cell-/)).toHaveLength(300)
  })

  it('says when nothing matches or nothing exists', async () => {
    m.getNetSurface.mockResolvedValue({ items: [] })
    renderMap()
    expect(await screen.findByTestId('surface-empty')).toBeInTheDocument()
  })
})

describe('the net on the board card', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks() })
  const card = () => renderApp(<NetCardBody net={net()} />, { path: '/r/widgets/w/default', route: '/r/:repo/w/:workflow' })

  it('shows a running net with its gauges and tickets (R20)', async () => {
    m.getNetLoop.mockResolvedValue(loop({ gauges: { surface: 60, reach: 70, mutation: null }, rounds, children: [child({ status: 'in_progress' }), child({ issue: 10, status: 'merged' })] }))
    card()
    expect(await screen.findByTestId('net-card-state-7')).toHaveTextContent('Running')
    expect(screen.getByTestId('mini-surface')).toHaveTextContent('60%')
    expect(screen.getByTestId('net-card-7')).toHaveTextContent('Round 2')
    expect(screen.getByTestId('net-card-7')).toHaveTextContent('2 tickets, 1 open')
    expect(screen.getByTestId('net-card-link-7')).toHaveAttribute('href', '/r/widgets/net/7')
  })

  it('shows why a net is paused (R21)', async () => {
    m.getNetLoop.mockResolvedValue(loop({ stop: { state: 'paused', reason: '' }, paused_reason: 'usage_limit' }))
    card()
    expect(await screen.findByTestId('net-card-state-7')).toHaveTextContent('Paused · Claude usage limit')
  })

  it('shows a finished net (R22)', async () => {
    m.getNetLoop.mockResolvedValue(loop({ stop: { state: 'targets_met', reason: '' }, gauges: { surface: 100, reach: 92, mutation: 85 }, rounds }))
    card()
    expect(await screen.findByTestId('net-card-state-7')).toHaveTextContent('Done · targets met')
  })
})
