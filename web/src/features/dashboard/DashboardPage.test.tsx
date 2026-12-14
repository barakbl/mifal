import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import DashboardPage from './DashboardPage'
import { makeDashboard, makeLane, makeRun, makeTipGroups } from './fixtures'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDashboard: vi.fn(), listRepos: vi.fn(), getAttention: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const repos = makeList([
  makeRepo({ workflows: [{ workflow: 'default', name: 'Development', type: 'dev', active_version: 1, backlog: 0, ready: 0, running: 0, failed: 0, in_review: 0, review: 0, done: 0 }] }),
  makeRepo({ id: 'blog', name: 'Blog', position: 1 }),
])

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(repos)
  m.getAttention.mockResolvedValue({ items: [], counts: { total: 3, by_kind: {}, by_repo: {} } })
})

const open = (qs = '') => renderApp(<DashboardPage />, { path: `/dashboard${qs}`, route: '/dashboard' })

describe('DashboardPage', () => {
  it('shows the Model tips section only when a run has a tip', async () => {
    const base = makeDashboard()
    m.getDashboard.mockResolvedValue({ ...base, breakdowns: { ...base.breakdowns, model_tips: makeTipGroups() } })
    const { unmount } = open()
    expect(await screen.findByTestId('model-tips-panel')).toBeInTheDocument()
    unmount()
    m.getDashboard.mockResolvedValue({ ...base, breakdowns: { ...base.breakdowns, model_tips: [] } })
    open()
    await screen.findByTestId('kpi-row')
    expect(screen.queryByTestId('model-tips-panel')).toBeNull()
  })

  it('shows skeletons while loading, then the KPIs and the timeline', async () => {
    m.getDashboard.mockReturnValue(new Promise(() => {}))
    const { unmount } = open()
    expect(screen.getByTestId('kpi-skeleton')).toBeInTheDocument()
    expect(screen.getByTestId('timeline-skeleton')).toBeInTheDocument()
    unmount()
    m.getDashboard.mockResolvedValue(makeDashboard())
    open()
    expect(await screen.findByTestId('kpi-row')).toBeInTheDocument()
    expect(screen.getByTestId('kpi-live')).toHaveTextContent('6')
    expect(screen.getByTestId('kpi-live')).toHaveTextContent('3 waiting for you')
    expect(screen.getByTestId('kpi-runs')).toHaveTextContent('89% ok')
    expect(screen.getByTestId('kpi-cost')).toHaveTextContent('$12.50')
    expect(screen.getByTestId('kpi-merge')).toHaveTextContent('80%')
    expect(await screen.findAllByTestId('run-bar')).toHaveLength(1)
    expect(screen.getByTestId('lane-label')).toHaveTextContent('#12')
  })

  it('asks the server for the 7d window with the browser tz and repeats repo from the URL', async () => {
    m.getDashboard.mockResolvedValue(makeDashboard())
    open('?repo=widgets')
    await screen.findByTestId('kpi-row')
    const p = m.getDashboard.mock.calls[0][0]
    expect(p.repo).toEqual(['widgets'])
    expect(Date.parse(p.to) - Date.parse(p.from)).toBe(7 * 86_400_000)
    expect(typeof p.tz).toBe('string')
  })

  it('opened with ?repo= it shows a removable chip; removing it widens to every repo', async () => {
    m.getDashboard.mockResolvedValue(makeDashboard())
    const { router } = open('?repo=widgets')
    const chip = await screen.findByTestId('chip-repo-widgets')
    await waitFor(() => expect(chip).toHaveTextContent('Repo: Widgets'))
    await userEvent.click(within(chip).getByRole('button', { name: /remove filter/i }))
    await waitFor(() => expect(router.state.location.search).toBe(''))
    expect(screen.queryByTestId('chip-repo-widgets')).toBeNull()
    await waitFor(() => expect(m.getDashboard.mock.calls.at(-1)?.[0].repo).toBeUndefined())
  })

  it('switching the window updates the URL and refetches', async () => {
    m.getDashboard.mockResolvedValue(makeDashboard())
    const { router } = open()
    await screen.findByTestId('kpi-row')
    expect(screen.getByTestId('window-7d')).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByTestId('window-24h'))
    expect(router.state.location.search).toBe('?win=24h')
    await waitFor(() => {
      const p = m.getDashboard.mock.calls.at(-1)![0]
      expect(Date.parse(p.to) - Date.parse(p.from)).toBe(86_400_000)
    })
  })

  it('shows a designed empty state that can widen to 30d', async () => {
    m.getDashboard.mockResolvedValue(makeDashboard({ lanes: [], total_lanes: 0 }))
    const { router } = open()
    expect(await screen.findByTestId('dashboard-empty')).toHaveTextContent('No runs in this window')
    await userEvent.click(screen.getByRole('button', { name: /widen to 30 days/i }))
    expect(router.state.location.search).toBe('?win=30d')
  })

  it('shows an error state with a retry that refetches', async () => {
    m.getDashboard.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(makeDashboard())
    open()
    const err = await screen.findByTestId('dashboard-error')
    expect(err).toHaveTextContent('boom')
    await userEvent.click(within(err).getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('kpi-row')).toBeInTheDocument()
  })

  it('hints when lanes were truncated', async () => {
    m.getDashboard.mockResolvedValue(makeDashboard({ truncated: true, total_lanes: 450 }))
    open()
    expect(await screen.findByTestId('truncated-hint')).toHaveTextContent('1 most recent tickets of 450')
  })

  it('clicking a bar opens the drawer with an Open run link and keeps the selection in the URL', async () => {
    const lane = makeLane({ runs: [makeRun({ seq: 2, status: 'failed', error_reason: 'retries_exhausted', pr: { number: 9, url: 'https://x/pull/9', state: 'open', merged_at: null } }), makeRun({ seq: 1 })] })
    m.getDashboard.mockResolvedValue(makeDashboard({ lanes: [lane] }))
    const { router } = open()
    const bars = await screen.findAllByTestId('run-bar')
    expect(bars).toHaveLength(2)
    await userEvent.click(bars.find((b) => b.getAttribute('data-seq') === '2')!)
    expect(router.state.location.search).toBe('?run=widgets%3A12%3A2')
    const link = await screen.findByTestId('drawer-open-run')
    expect(link).toHaveAttribute('href', '/r/widgets/runs/12/2')
    expect(screen.getByTestId('drawer-error')).toHaveTextContent('retries_exhausted')
    expect(screen.getByTestId('drawer-pr')).toHaveTextContent('PR #9')
    await userEvent.keyboard('{Escape}')
    // the first focus in the drawer can land on a hint, whose tooltip then takes the first Escape
    if (router.state.location.search !== '') await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(router.state.location.search).toBe(''))
  })

  it('shows the three panels below the timeline, and a skeleton while loading', async () => {
    m.getDashboard.mockReturnValue(new Promise(() => {}))
    const { unmount } = open()
    expect(screen.getByTestId('panels-skeleton')).toBeInTheDocument()
    unmount()
    m.getDashboard.mockResolvedValue(makeDashboard())
    open()
    expect(await screen.findByTestId('activity-panel')).toBeInTheDocument()
    expect(screen.getByTestId('failures-panel')).toBeInTheDocument()
    expect(screen.getByTestId('spend-panel')).toBeInTheDocument()
  })

  it('clicking a day zooms the timeline to that day in the URL and refetches', async () => {
    m.getDashboard.mockResolvedValue(makeDashboard())
    const { router } = open()
    const bars = await screen.findAllByTestId('day-bar')
    await userEvent.click(bars[0])
    const sp = new URLSearchParams(router.state.location.search)
    expect(sp.get('win')).toBe('custom')
    const from = new Date(sp.get('from')!)
    expect(from.getFullYear()).toBe(2026)
    expect(from.getDate()).toBe(1)
    expect(from.getHours()).toBe(0)
    expect(Date.parse(sp.get('to')!) - from.getTime()).toBeGreaterThanOrEqual(23 * 3_600_000)
    await waitFor(() => expect(m.getDashboard.mock.calls.at(-1)![0].from).toBe(sp.get('from')))
  })

  it('clicking a failure reason filters the page (chip, URL and API param); clicking it again clears it', async () => {
    m.getDashboard.mockResolvedValue(makeDashboard())
    const { router } = open()
    const rows = await screen.findAllByTestId('reason-row')
    await userEvent.click(rows[0])
    expect(router.state.location.search).toBe('?reason=retries_exhausted')
    expect(await screen.findByTestId('chip-reason-retries_exhausted')).toBeInTheDocument()
    await waitFor(() => expect(m.getDashboard.mock.calls.at(-1)![0].reason).toBe('retries_exhausted'))
    await userEvent.click(screen.getAllByTestId('reason-row')[0])
    await waitFor(() => expect(router.state.location.search).toBe(''))
  })

  it('shows one line with the inbox count instead of the old Needs you panel', async () => {
    m.getDashboard.mockResolvedValue(makeDashboard())
    open()
    const line = await screen.findByTestId('dashboard-inbox-line')
    await waitFor(() => expect(line).toHaveTextContent('3 things need you.'))
    expect(screen.getByRole('link', { name: 'Open the Inbox' })).toHaveAttribute('href', '/inbox')
    expect(screen.queryByTestId('attention-item')).toBeNull()
  })

  it('clicking a repo or a board in the spend panel adds it as a filter', async () => {
    m.getDashboard.mockResolvedValue(makeDashboard())
    const { router } = open()
    const places = await screen.findByTestId('spend-places')
    await userEvent.click(within(places).getByTestId('spend-row'))
    expect(router.state.location.search).toBe('?repo=widgets')
    await userEvent.click(screen.getByTestId('spend-where-boards'))
    await userEvent.click(within(screen.getByTestId('spend-places')).getByTestId('spend-row'))
    await waitFor(() => expect(router.state.location.search).toBe('?repo=widgets&board=default'))
  })

  it('on mobile the timeline is a list grouped by day and the filters live in a sheet', async () => {
    window.matchMedia = ((q: string) => ({ matches: q.includes('max-width: 767px'), media: q, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia
    m.getDashboard.mockResolvedValue(makeDashboard())
    open()
    expect(await screen.findByTestId('mobile-list')).toBeInTheDocument()
    expect(screen.queryByTestId('timeline')).toBeNull()
    expect(screen.getAllByTestId('mobile-run-row')).toHaveLength(1)
    await userEvent.click(screen.getByTestId('open-filters'))
    expect(await screen.findByTestId('filters-sheet')).toBeInTheDocument()
  })
})
