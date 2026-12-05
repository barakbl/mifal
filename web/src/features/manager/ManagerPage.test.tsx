import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { ManagerEvent, ManagerEventFilter } from '@/lib/api/types'
import ManagerPage from './ManagerPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), queryManagerEvents: vi.fn(), getManagerSummary: vi.fn(), undoManagerEvent: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const ev = (id: number, over: Partial<Omit<ManagerEvent, 'data'>> & { data?: ManagerEvent['data'] } = {}): ManagerEvent => ({
  id, at: `2026-12-05T10:0${id}:00Z`, kind: 'detected', problem_key: 'k1', ticket: 7, text: `event ${id}`, link: '', data: {}, ...over,
})

const EVENTS: ManagerEvent[] = [
  ev(6, { kind: 'action', text: 'Manager did: Resume', data: { auto: true, undo: { undoable: true }, model: 'sonnet', cost_usd: 0.12, kind: 'run_failed' } }),
  ev(5, { kind: 'decision', text: 'It looks transient', data: { analysis: 'It looks transient', model: 'sonnet', cost_usd: 0.12, recommended: 0, options: [{ action: 'resume', label: 'Resume the run', why: 'Continues' }] } }),
  ev(4, { kind: 'detected', text: 'Run failed on #7' }),
  ev(3, { kind: 'action', at: '2026-12-04T09:00:00Z', problem_key: 'k0', text: 'Manager did: Retry', data: { auto: true, undone: 2, undo: { undoable: true } } }),
]

/** A server that applies the filters to EVENTS. */
function serve(f: ManagerEventFilter): ManagerEvent[] {
  return EVENTS.filter(
    (e) => (!f.kind || e.kind === f.kind) && (!f.auto || e.data.auto === true) && (!f.needs_me || e.problem_key === 'k1'),
  )
}

function renderPage(route = '/r/widgets/manager') {
  return renderApp(<ManagerPage />, { path: route, route: '/r/:repo/manager' })
}

describe('ManagerPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.queryManagerEvents.mockImplementation((_repo: string, f: ManagerEventFilter) => Promise.resolve(serve(f)))
    m.getManagerSummary.mockResolvedValue([
      { day: '2026-12-05', handled_alone: 1, waiting: 2, cost_usd: 0.24 },
      { day: '2026-12-04', handled_alone: 0, waiting: 0, cost_usd: 0 },
    ])
    m.undoManagerEvent.mockResolvedValue({ ok: true, message: 'Undone' })
  })

  it('lists the events newest first, grouped by day, with the cause, model and cost', async () => {
    renderPage()
    const rows = await screen.findAllByTestId('manager-event')
    expect(rows.map((r) => r.id)).toEqual(['event-6', 'event-5', 'event-4', 'event-3'])
    const days = screen.getAllByTestId('manager-day')
    expect(days.map((d) => d.getAttribute('aria-label'))).toEqual(['2026-12-05', '2026-12-04'])
    expect(within(rows[0]).getByTestId('manager-event-cause')).toHaveTextContent('run_failed')
    expect(within(rows[0]).getByTestId('manager-event-model')).toHaveTextContent('sonnet')
    expect(within(rows[0]).getByTestId('manager-event-cost')).toHaveTextContent('$0.12')
    expect(within(rows[1]).getByText(/Resume the run/)).toBeInTheDocument()
  })

  it('shows the per-day summary line', async () => {
    renderPage()
    await screen.findAllByTestId('manager-event')
    expect(await screen.findByTestId('manager-today')).toHaveTextContent('Handled alone 1 · waiting for you 2 · $0.24')
    expect(within(days0()).getByTestId('manager-day-summary')).toHaveTextContent('Handled alone 1 · waiting for you 2 · $0.24')
  })

  it('narrows by kind, by "acted automatically" and by "needs me" through the API', async () => {
    renderPage()
    await screen.findAllByTestId('manager-event')
    await userEvent.selectOptions(screen.getByTestId('manager-kind'), 'action')
    await waitFor(() => expect(m.queryManagerEvents).toHaveBeenLastCalledWith('widgets', expect.objectContaining({ kind: 'action' }), ))
    await waitFor(() => expect(screen.getAllByTestId('manager-event').map((r) => r.id)).toEqual(['event-6', 'event-3']))
    await userEvent.click(screen.getByTestId('manager-auto'))
    await waitFor(() => expect(m.queryManagerEvents).toHaveBeenLastCalledWith('widgets', expect.objectContaining({ kind: 'action', auto: true })))
    await userEvent.click(screen.getByTestId('manager-needs-me'))
    await waitFor(() => expect(m.queryManagerEvents).toHaveBeenLastCalledWith('widgets', expect.objectContaining({ needs_me: true, auto: true })))
    await waitFor(() => expect(screen.getAllByTestId('manager-event').map((r) => r.id)).toEqual(['event-6']))
    expect(screen.getByTestId('manager-needs-me')).toHaveAttribute('aria-pressed', 'true')
  })

  it('offers Undo where it is available and calls the API', async () => {
    renderPage()
    const rows = await screen.findAllByTestId('manager-event')
    expect(screen.getAllByTestId('manager-event-undo')).toHaveLength(1) // the undone action has none
    await userEvent.click(within(rows[0]).getByTestId('manager-event-undo'))
    await waitFor(() => expect(m.undoManagerEvent).toHaveBeenCalledWith('widgets', 6))
  })

  it('highlights the entries of the problem in the address', async () => {
    renderPage('/r/widgets/manager?problem=k0')
    await screen.findAllByTestId('manager-event')
    const marked = screen.getAllByTestId('manager-event').filter((r) => r.dataset.highlighted === 'true')
    expect(marked.map((r) => r.id)).toEqual(['event-3'])
  })

  it('stacks an entry on a phone and lays it out in a row from the sm breakpoint', async () => {
    renderPage()
    const [first] = await screen.findAllByTestId('manager-event')
    expect(first.className).toContain('flex-col')
    expect(first.className).toContain('sm:flex-row')
    expect(within(first).getByTestId('manager-event-undo').className).toContain('max-md:h-11')
  })

  it('shows the empty state', async () => {
    m.queryManagerEvents.mockResolvedValue([])
    renderPage()
    expect(await screen.findByTestId('manager-empty')).toHaveTextContent('Nothing yet')
  })
})

function days0(): HTMLElement {
  return screen.getAllByTestId('manager-day')[0]
}
