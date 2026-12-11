import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { DailyPreview } from '@/lib/api/types'
import DailyStartPage from './DailyStartPage'
import { participant, view } from './testData'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getAttention: vi.fn(), dailyPreview: vi.fn(), startDaily: vi.fn(), joinDaily: vi.fn() } }
})
const store = new Map<string, string>()
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const READY: DailyPreview = {
  participants: [participant('a', 'Coder', 12), participant('b', 'Reviewer', 13, { run_status: 'waiting', in_progress: false })],
  running: null, blocked: null,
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
    m.dailyPreview.mockResolvedValue({ participants: [], running: null, blocked: 'no_participants' })
    renderPage()
    const start = await screen.findByTestId('daily-start')
    expect(start).toBeDisabled()
    expect(screen.getByTestId('daily-why')).toHaveTextContent('at least one agent with an active ticket or run')
    expect(start).toHaveAccessibleDescription(/at least one agent/)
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
})
