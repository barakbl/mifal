import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { DailyHistory } from './DailyHistory'
import { summaryRow } from './fixtures'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listDailies: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function renderHistory() {
  return renderApp(<DailyHistory repo="widgets" />, { path: '/r/widgets/dailies', route: '/r/:repo/dailies' })
}

describe('DailyHistory', () => {
  beforeEach(() => {
    stubMatchMedia()
    vi.resetAllMocks()
  })

  it('shows the window each daily covered', async () => {
    m.listDailies.mockResolvedValue({
      items: [summaryRow(2, { since: '2026-12-09T09:12:00Z', until: '2026-12-10T09:30:00Z' }), summaryRow(1, { since: '2026-12-02T00:00:00Z', window_capped: true })],
      total: 2, limit: 20, offset: 0,
    })
    renderHistory()
    expect(await screen.findByTestId('daily-window-2')).toHaveTextContent(/^Since \w{3} 9 Dec · \d\d:\d\d$/)
    expect(screen.getByTestId('daily-window-1')).toHaveTextContent('Last 7 days')
  })

  it('shows a loading state, then the rows with date, duration and status', async () => {
    m.listDailies.mockResolvedValue({
      items: [summaryRow(2), summaryRow(1, { status: 'summary_failed', items: 0 })], total: 2, limit: 20, offset: 0,
    })
    renderHistory()
    expect(screen.getByTestId('daily-history-loading')).toHaveAttribute('aria-busy', 'true')
    expect(await screen.findByTestId('daily-history')).toBeInTheDocument()
    expect(screen.getByText('2 saved')).toBeInTheDocument()
    expect(screen.getAllByText(/14 min/)).toHaveLength(2)
    expect(screen.getByText('Done')).toBeInTheDocument()
    expect(screen.getByText('No summary')).toBeInTheDocument()
    expect(screen.getByText('The summary failed; the transcript is saved.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /load more/i })).toBeNull()
    expect(screen.getAllByRole('link')[0]).toHaveAttribute('href', '/r/widgets/dailies/2')
  })

  it('says so when there is nothing yet', async () => {
    m.listDailies.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 })
    renderHistory()
    expect(await screen.findByTestId('daily-history-empty')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start the first daily' })).toHaveAttribute('href', '/r/widgets')
  })

  it('does not make Base UI warn about a link rendered as a button', async () => {
    const err = vi.spyOn(console, 'error').mockImplementation(() => {})
    m.listDailies.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 })
    renderHistory()
    await screen.findByTestId('daily-history-empty')
    expect(err.mock.calls.filter((c) => String(c[0]).includes('nativeButton'))).toEqual([])
    err.mockRestore()
  })

  it('shows the error with its status and retries', async () => {
    m.listDailies.mockRejectedValueOnce(new HttpError(500, 'boom')).mockResolvedValue({ items: [summaryRow(1)], total: 1, limit: 20, offset: 0 })
    renderHistory()
    const alert = await screen.findByTestId('daily-history-error')
    expect(alert).toHaveTextContent('HTTP 500')
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('daily-history')).toBeInTheDocument()
  })

  it('pages: Load more appends the next page', async () => {
    const first = Array.from({ length: 20 }, (_, i) => summaryRow(30 - i))
    m.listDailies.mockImplementation(async (_repo: string, _limit: number, offset: number) =>
      offset === 0
        ? { items: first, total: 22, limit: 20, offset: 0 }
        : { items: [summaryRow(10), summaryRow(9)], total: 22, limit: 20, offset },
    )
    renderHistory()
    await userEvent.click(await screen.findByRole('button', { name: /load more/i }))
    await waitFor(() => expect(screen.getAllByTestId('daily-status')).toHaveLength(22))
    expect(m.listDailies).toHaveBeenLastCalledWith('widgets', 20, 20)
    expect(screen.queryByRole('button', { name: /load more/i })).toBeNull()
  })

  it('shows a daily once when a new one shifts the pages between Load more taps', async () => {
    const first = Array.from({ length: 20 }, (_, i) => summaryRow(30 - i))
    m.listDailies.mockImplementation(async (_repo: string, _limit: number, offset: number) =>
      offset === 0
        ? { items: first, total: 22, limit: 20, offset: 0 }
        : { items: [summaryRow(11), summaryRow(10)], total: 22, limit: 20, offset }, // 11 was the last row of page 0
    )
    renderHistory()
    await userEvent.click(await screen.findByRole('button', { name: /load more/i }))
    await waitFor(() => expect(screen.getAllByTestId('daily-status')).toHaveLength(21))
    expect(screen.getAllByRole('link').filter((l) => l.getAttribute('href') === '/r/widgets/dailies/11')).toHaveLength(1)
  })
})
