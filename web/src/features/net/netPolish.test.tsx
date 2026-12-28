import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { ChildTicket, NetLoopState, NetView, SurfaceDetail, Survey } from '@/lib/api/types'
import { checkChipLabel } from './FinalReport'
import { MiniGauge } from './Gauge'
import GaugesPage from './GaugesPage'
import { NetDialog } from './NetDialog'
import NetPage from './NetPage'
import SurfaceMapPage from './SurfaceMapPage'
import SurveyPage from './SurveyPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listNets: vi.fn(), startNet: vi.fn(), getNet: vi.fn(), getNetLoop: vi.fn(), getNetSurface: vi.fn(), approveNet: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const survey = (): Survey => ({
  summary: 's', languages: [], surfaces: [], counts: {}, outside_services: [], harness: null,
  targets: { surface: 100, reach: 90, mutation: 80 }, plateau_rounds: 2, budget_usd: 12, allowed_differences: [], reason: '',
})
const net = (over: Partial<NetView> = {}): NetView => ({ issue: 7, state: 'ready', scope: 'repo', paths: [], area: '', harness_issue: null, survey: survey(), check_folders: [], ...over })
const child = (over: Partial<ChildTicket> = {}): ChildTicket => ({ issue: 9, kind: 'scenario', targets: ['a'], status: 'open', pr: null, cost_usd: 0.5, round: 1, ...over })
const loop = (over: Partial<NetLoopState> = {}): NetLoopState => ({
  issue: 7, stop: { state: 'paused', reason: '' }, gauges: { surface: null, reach: null, mutation: null }, rounds: [], children: [], spent_usd: 0,
  paused_reason: 'queued', bugs: [], dead_code: [], survivors: [], weak: [], uncovered: [], unavailable: {}, round_open: false, check_step: null, user_paused: false, next_step: '', measuring: false, missing: [], programs: [], measured_on: '', result_sent: false, ...over,
})

describe('checkChipLabel', () => {
  it('reads name and version from the note', () => {
    expect(checkChipLabel(['Dev: v2 (active) checks the safety net'])).toBe('Dev v2')
  })
  it('keeps a workflow name that has a colon', () => {
    expect(checkChipLabel(['Dev: fast: v3 (active) checks it'])).toBe('Dev: fast v3')
  })
  it('falls back to the plain text', () => {
    expect(checkChipLabel(['something else'])).toBe('something else')
  })
  it('is empty for no notes', () => {
    expect(checkChipLabel([])).toBe('')
  })
})

describe('MiniGauge', () => {
  it('uses the full gauge label', () => {
    render(<MiniGauge name="surface" value={50} target={100} />)
    expect(screen.getByTestId('mini-surface')).toHaveTextContent('Surface coverage')
    expect(screen.getByRole('img')).toHaveAccessibleName('Surface coverage 50%, target 100%')
  })
})

describe('NetDialog scope radios', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks(); m.listNets.mockResolvedValue([]) })
  it('has one tab stop and moves with the arrow keys', async () => {
    renderApp(<NetDialog open onClose={() => {}} />, { path: '/r/widgets/net', route: '/r/:repo/net' })
    const repo = await screen.findByTestId('scope-repo')
    expect(repo).toHaveAttribute('tabindex', '0')
    expect(screen.getByTestId('scope-paths')).toHaveAttribute('tabindex', '-1')
    repo.focus()
    await userEvent.keyboard('{ArrowDown}')
    expect(screen.getByTestId('scope-paths')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('scope-paths')).toHaveFocus()
    await userEvent.keyboard('{ArrowUp}{ArrowUp}')
    expect(screen.getByTestId('scope-area')).toHaveFocus()
  })
})

describe('NetPage', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks() })
  const page = () => renderApp(<NetPage />, { path: '/r/widgets/net', route: '/r/:repo/net' })
  it('shows a skeleton while loading, then friendly state labels', async () => {
    m.listNets.mockResolvedValue([net({ state: 'ready' }), net({ issue: 8, state: 'approved' })])
    page()
    expect(screen.getByTestId('net-loading')).toBeInTheDocument()
    expect(await screen.findByTestId('net-state-7')).toHaveTextContent('Needs your approval')
    expect(screen.getByTestId('net-state-8')).toHaveTextContent('Running')
  })
  it('shows an error with a retry', async () => {
    m.listNets.mockRejectedValueOnce(new HttpError(500, 'boom')).mockResolvedValue([])
    page()
    expect(await screen.findByTestId('net-error')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /retry|try again/i }))
    expect(await screen.findByTestId('net-list')).toBeInTheDocument()
  })
})

describe('NetNav', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks() })
  it('links the survey and the findings from the gauges page', async () => {
    m.listNets.mockResolvedValue([net({ issue: 5, state: 'closed' }), net({ issue: 7, state: 'approved' })])
    renderApp(<GaugesPage />, { path: '/r/widgets/net/gauges', route: '/r/:repo/net/gauges' })
    expect(await screen.findByRole('link', { name: 'Survey' })).toHaveAttribute('href', '/r/widgets/net/7')
    expect(screen.getByRole('link', { name: /Suspected bugs/ })).toHaveAttribute('href', '/r/widgets/net/7/findings')
  })
})

describe('paused banner', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks() })
  it('counts open tickets and links the board', async () => {
    m.getNet.mockResolvedValue(net({ state: 'approved' }))
    m.getNetLoop.mockResolvedValue(loop({ children: [child(), child({ issue: 10, status: 'in_progress' }), child({ issue: 11, status: 'merged' })] }))
    renderApp(<SurveyPage />, { path: '/r/widgets/net/7', route: '/r/:repo/net/:issue' })
    expect(await screen.findByTestId('net-paused-more')).toHaveTextContent('2 open tickets')
    expect(screen.getByTestId('net-paused-board')).toHaveAttribute('href', '/r/widgets')
  })
})

describe('surface map names', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks() })
  const item = (id: string, name: string): SurfaceDetail => ({ id, kind: 'http_route', name, area: 'app', status: 'covered', scenarios: [], reach: [], survivors: [] })
  it('shows the focused name and filters by search', async () => {
    m.getNetSurface.mockResolvedValue({ items: [item('http_route:/a', '/alpha'), item('http_route:/b', '/beta')] })
    renderApp(<SurfaceMapPage />, { path: '/r/widgets/net/7/surface', route: '/r/:repo/net/:issue/surface' })
    const cell = await screen.findByTestId('surface-cell-http_route:/a')
    await userEvent.hover(cell)
    expect(screen.getByTestId('surface-peek')).toHaveTextContent('/alpha')
    await userEvent.type(screen.getByTestId('surface-search'), 'bet')
    expect(screen.queryByTestId('surface-cell-http_route:/a')).toBeNull()
    expect(screen.getByTestId('surface-cell-http_route:/b')).toBeInTheDocument()
  })
})

describe('survey validation and errors', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks(); m.getNet.mockResolvedValue(net()) })
  const page = () => renderApp(<SurveyPage />, { path: '/r/widgets/net/7', route: '/r/:repo/net/:issue' })
  it('marks the bad field and says the range', async () => {
    page()
    const input = await screen.findByTestId('target-surface')
    expect(input).not.toHaveAttribute('aria-invalid')
    await userEvent.clear(input)
    await userEvent.type(input, '120')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText('A number from 0 to 100')).toBeInTheDocument()
    await userEvent.clear(screen.getByTestId('budget'))
    await userEvent.type(screen.getByTestId('budget'), '0')
    expect(screen.getByTestId('budget')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByTestId('target-reach')).not.toHaveAttribute('aria-invalid')
  })
  it('shows an approve error inline', async () => {
    m.approveNet.mockRejectedValue(new HttpError(422, 'bad net config'))
    page()
    await userEvent.click(await screen.findByTestId('survey-approve'))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('bad net config'))
    expect(screen.getByTestId('target-surface')).toHaveValue('100')
  })
})
