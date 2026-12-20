import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { DailyPreview } from '@/lib/api/types'
import DailyStartPage from './DailyStartPage'
import { participant, recap, view } from './testData'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getAttention: vi.fn(), dailyPreview: vi.fn(), startDaily: vi.fn(), joinDaily: vi.fn() } }
})
const store = new Map<string, string>()
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const READY: DailyPreview = {
  participants: [participant('a', 'Coder', 12), participant('b', 'Reviewer', 13, { run_status: 'waiting', in_progress: false })],
  running: null, blocked: null, recap: null,
}

function renderPage() {
  return renderApp(<DailyStartPage />, { path: '/r/widgets/daily', route: '/r/:repo/daily' })
}

describe('DailyStartPage', () => {
  afterEach(() => vi.unstubAllGlobals())
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    vi.stubGlobal('localStorage', { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) })
    store.clear()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getAttention.mockResolvedValue({ items: [] })
    m.dailyPreview.mockResolvedValue(READY)
  })

  it('shows a loading state, then the participants and an enabled Start', async () => {
    m.dailyPreview.mockReturnValue(new Promise(() => {}))
    renderPage()
    expect(await screen.findByTestId('daily-loading')).toBeInTheDocument()
    expect(screen.queryByTestId('daily-start')).toBeNull()
  })

  it('lists each agent with its ticket and title, and Start is enabled', async () => {
    renderPage()
    const list = await screen.findByTestId('daily-participants')
    expect(list).toHaveTextContent('Coder')
    expect(list).toHaveTextContent('#12')
    expect(list).toHaveTextContent('Work of Reviewer')
    expect(list).toHaveTextContent('Waiting for a person')
    expect(screen.getByTestId('daily-start')).toBeEnabled()
  })

  it('without active agents Start is disabled and says why', async () => {
    m.dailyPreview.mockResolvedValue({ participants: [], running: null, blocked: 'no_participants', recap: null })
    renderPage()
    const start = await screen.findByTestId('daily-start')
    expect(start).toBeDisabled()
    expect(screen.getByTestId('daily-why')).toHaveTextContent('Nothing happened since the last daily')
    expect(start).toHaveAccessibleDescription(/Nothing happened/)
  })

  it('while the usage limit is in effect Start is disabled and says why', async () => {
    m.dailyPreview.mockResolvedValue({ ...READY, blocked: 'usage_limit' })
    renderPage()
    expect(await screen.findByTestId('daily-start')).toBeDisabled()
    expect(screen.getByTestId('daily-why')).toHaveTextContent('usage limit')
  })

  it('a running daily shows Join instead of Start, and Join opens it', async () => {
    const running = view({ id: 9, started_by: 'Dana', participants: 5 })
    m.dailyPreview.mockResolvedValue({ ...READY, running, blocked: 'daily_running' })
    m.joinDaily.mockResolvedValue({})
    const { router } = renderPage()
    expect(await screen.findByTestId('daily-running')).toHaveTextContent('by Dana')
    expect(screen.queryByTestId('daily-start')).toBeNull()
    await userEvent.click(screen.getByTestId('daily-join'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/daily/9'))
    expect(m.joinDaily).toHaveBeenCalledWith('widgets', 9, expect.objectContaining({ name: 'You' }))
  })

  it('Start creates the daily with the chosen name and opens it', async () => {
    m.startDaily.mockResolvedValue(view({ id: 11 }))
    const { router } = renderPage()
    const name = await screen.findByTestId('daily-name')
    await userEvent.clear(name)
    await userEvent.type(name, 'Dana K.')
    await userEvent.click(screen.getByTestId('daily-start'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/daily/11'))
    expect(m.startDaily).toHaveBeenCalledWith('widgets', { user_id: expect.any(String), name: 'Dana K.' })
  })

  it('a failed start shows the error with Retry, and Retry starts again', async () => {
    m.startDaily.mockRejectedValueOnce(new HttpError(500, 'boom')).mockResolvedValueOnce(view({ id: 12 }))
    const { router } = renderPage()
    await userEvent.click(await screen.findByTestId('daily-start'))
    expect(await screen.findByTestId('daily-error')).toHaveTextContent('Could not start the daily')
    await userEvent.click(screen.getByTestId('daily-retry'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/daily/12'))
    expect(m.startDaily).toHaveBeenCalledTimes(2)
  })

  it('a refused start (409) says a daily is already running instead of an empty error', async () => {
    m.startDaily.mockRejectedValueOnce(new HttpError(409, 'daily_running'))
    renderPage()
    await userEvent.click(await screen.findByTestId('daily-start'))
    expect(await screen.findByTestId('daily-error')).toHaveTextContent('A daily is already running')
  })

  it('a failed preview shows a retryable error', async () => {
    m.dailyPreview.mockRejectedValueOnce(new HttpError(500, 'down')).mockResolvedValue(READY)
    renderPage()
    expect(await screen.findByTestId('daily-preview-error')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('daily-participants')).toBeInTheDocument()
  })

  it('puts each separator after its item, so a wrapped line never starts with a dot', async () => {
    m.dailyPreview.mockResolvedValue({ ...READY, recap: recap() })
    renderPage()
    const line = await screen.findByTestId('daily-recap-line')
    const items = [...line.querySelectorAll(':scope > span')].filter((el) => el.querySelector('button'))
    expect(items.length).toBeGreaterThan(1)
    items.forEach((el, i) => {
      const dot = [...el.children].find((c) => c.textContent === '·')
      expect(dot, `item ${i}`).toBe(i < items.length - 1 ? el.lastElementChild : undefined)
    })
  })

  it('shows the "Since last daily" line with counts that open their tickets', async () => {
    m.dailyPreview.mockResolvedValue({ ...READY, recap: recap() })
    renderPage()
    const line = await screen.findByTestId('daily-recap-line')
    expect(line).toHaveTextContent(/Since \w{3} 9 Dec · \d\d:\d\d:/)
    expect(line).toHaveTextContent('1 merged')
    expect(line).toHaveTextContent('1 failed')
    expect(line).toHaveTextContent('1 closed')
    expect(line).toHaveTextContent('1 new')
    expect(line).toHaveTextContent('1 open items')
    expect(screen.queryByTestId('recap-list-merged')).toBeNull()
    await userEvent.click(screen.getByTestId('recap-count-merged'))
    const list = screen.getByTestId('recap-list-merged')
    expect(list).toHaveTextContent('Dark mode')
    expect(list).toHaveTextContent('1 h 30 min')
    expect(list).toHaveTextContent('$1.50')
    expect(screen.getByRole('link', { name: '#21' })).toHaveAttribute('href', '/r/widgets/runs/21/2')
    await userEvent.click(screen.getByTestId('recap-count-failed'))
    expect(screen.queryByTestId('recap-list-merged')).toBeNull()
    expect(screen.getByTestId('recap-list-failed')).toHaveTextContent('step_failed: tests')
  })

  it('says "Last 7 days" when the window is capped', async () => {
    m.dailyPreview.mockResolvedValue({ ...READY, recap: recap({ capped: true }) })
    renderPage()
    expect(await screen.findByTestId('daily-recap-line')).toHaveTextContent('Last 7 days:')
  })

  it('after a failed join, says the daily ended instead of offering a Retry that starts a new one', async () => {
    const running = { id: 5, started_at: '2026-12-10T09:30:00Z', started_by: 'x', participants: 2 }
    m.dailyPreview.mockResolvedValueOnce({ ...READY, running }).mockResolvedValue(READY)
    m.joinDaily.mockRejectedValue(new HttpError(409, 'not_running'))
    renderPage()
    await userEvent.click(await screen.findByTestId('daily-join'))
    expect(await screen.findByTestId('daily-ended')).toHaveTextContent('That daily has ended.')
    expect(screen.queryByTestId('daily-retry')).toBeNull()
    expect(m.startDaily).not.toHaveBeenCalled()
    expect(screen.getByTestId('daily-start-new')).toBeEnabled()
  })

  it('names the window in the no_participants hint', async () => {
    m.dailyPreview.mockResolvedValue({ participants: [], running: null, blocked: 'no_participants', recap: recap({ capped: true, counts: { merged: 0, failed: 0, closed: 0, new: 0, open_items: 0 }, merged: [], failed: [], closed: [], new: [], items: [] }) })
    renderPage()
    expect(await screen.findByTestId('daily-why')).toHaveTextContent('Nothing happened in the last 7 days, and no agent')
    expect(screen.getByTestId('daily-recap-line')).toHaveTextContent('Nothing happened in the last 7 days')
  })

  it('has one brain line when a note warned about a failure or was flagged, and none otherwise', async () => {
    m.dailyPreview.mockResolvedValue({ ...READY, recap: recap({ brain: { warned: 3, missed: 2, flagged: 1 } }) })
    const { unmount } = renderPage()
    expect(await screen.findByTestId('recap-brain')).toHaveTextContent('Brain: 3 failures a note warns about, 2 with the note missing; 1 note flagged.')
    unmount()
    m.dailyPreview.mockResolvedValue({ ...READY, recap: recap({ brain: { warned: 0, missed: 0, flagged: 2 } }) })
    const second = renderPage()
    expect(await screen.findByTestId('recap-brain')).toHaveTextContent('Brain: 2 notes flagged.')
    second.unmount()
    m.dailyPreview.mockResolvedValue({ ...READY, recap: recap({ brain: { warned: 0, missed: 0, flagged: 0 } }) })
    renderPage()
    await screen.findByTestId('daily-recap-line')
    expect(screen.queryByTestId('recap-brain')).toBeNull()
  })

  it('counts only the proposed items and lists the same ones', async () => {
    const r = recap({
      items: [
        { id: 'i1', title: 'Retry login', status: 'proposed', ticket: null, ticket_state: null, url: null },
        { id: 'i2', title: 'Already dropped', status: 'dropped', ticket: null, ticket_state: null, url: null },
      ],
    })
    m.dailyPreview.mockResolvedValue({ ...READY, recap: r })
    renderPage()
    expect(await screen.findByTestId('daily-recap-line')).toHaveTextContent('1 open items')
    await userEvent.click(screen.getByTestId('recap-count-items'))
    const list = screen.getByTestId('recap-list-items')
    expect(list).toHaveTextContent('Retry login')
    expect(list).not.toHaveTextContent('Already dropped')
    expect(list).toHaveClass('max-h-80')
  })

  it('on a recap-only day Start is enabled with no participants', async () => {
    m.dailyPreview.mockResolvedValue({ participants: [], running: null, blocked: null, recap: recap() })
    renderPage()
    expect(await screen.findByTestId('daily-start')).toBeEnabled()
    expect(screen.queryByTestId('daily-participants')).toBeNull()
    expect(screen.getByTestId('daily-recap-line')).toHaveTextContent('1 merged')
  })

  it('a joiner of a running daily still sees the recap line', async () => {
    const running = view({ id: 9, started_by: 'Dana', participants: 5 })
    m.dailyPreview.mockResolvedValue({ ...READY, running, blocked: 'daily_running', recap: recap() })
    renderPage()
    expect(await screen.findByTestId('daily-recap-line')).toHaveTextContent('1 merged')
    expect(screen.getByTestId('daily-join')).toBeInTheDocument()
  })
})
