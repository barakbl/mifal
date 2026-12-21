import { act, screen, waitFor, within } from '@testing-library/react'
import { QueryClient } from '@tanstack/react-query'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { DailyView } from '@/lib/api/types'
import DailyPage from './DailyPage'
import { item, summaryRow, view } from './fixtures'
import { recap } from './testData'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: { getDaily: vi.fn(), retryDailySummary: vi.fn(), decideDailyItem: vi.fn(), listWorkflows: vi.fn(), listDailies: vi.fn(), listRepos: vi.fn() },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const wf = (id: string, name: string, active: number | null) => ({ meta: { id, name, active_version: active } })

function renderDaily(id = 7) {
  return renderApp(<DailyPage />, { path: `/r/widgets/dailies/${id}`, route: '/r/:repo/dailies/:id' })
}

describe('DailyPage', () => {
  beforeEach(() => {
    stubMatchMedia()
    vi.resetAllMocks()
    m.listWorkflows.mockResolvedValue([wf('old', 'Old', null), wf('bugs', 'Bugs', 1), wf('feat', 'Features', 2)])
    m.listDailies.mockResolvedValue({ items: [summaryRow(7)], total: 1, limit: 20, offset: 0 })
  })
  afterEach(() => vi.useRealTimers())

  it('shows the summary, the action items and the read-only transcript of a done daily', async () => {
    m.getDaily.mockResolvedValue(view(7))
    renderDaily()
    expect(await screen.findByTestId('daily-summary-text')).toHaveTextContent('Five agents reported.')
    expect(screen.getByTestId('daily-transcript')).toHaveTextContent('Orphan-stub detection done')
    expect(screen.getByText('Progress so far')).toBeInTheDocument()
    expect(screen.getByTestId('daily-readonly')).toHaveTextContent('read-only')
    expect(screen.getByTestId('daily-ended-line')).toHaveTextContent('Daily ended by the scrum master · 14 min')
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.getByTestId('daily-item-a')).toHaveAttribute('data-status', 'proposed')
  })

  it('shows the "Since last daily" section above the summary, with the window and linked tickets', async () => {
    m.getDaily.mockResolvedValue(view(7, { recap: recap(), since: '2026-12-09T09:12:00Z', until: '2026-12-11T09:00:00Z' }))
    renderDaily()
    const section = await screen.findByTestId('daily-recap-section')
    expect(section).toHaveTextContent('Since last daily')
    expect(screen.getByTestId('daily-recap-window')).toHaveTextContent(/Since \w{3} 9 Dec · \d\d:\d\d/)
    expect(within(section).getByTestId('recap-merged-21')).toHaveTextContent('Dark mode')
    expect(within(section).getByRole('link', { name: '#21' })).toHaveAttribute('href', '/r/widgets/runs/21/2')
    expect(within(section).getByRole('link', { name: '#22' })).toHaveAttribute('href', '/r/widgets/runs/22/1')
    expect(within(section).getByTestId('recap-closed-23')).toHaveTextContent('closed without a merge')
    expect(within(section).getByTestId('recap-new-24')).toHaveTextContent('from daily action item')
    expect(within(section).getByTestId('recap-item-i1')).toHaveTextContent('still proposed')
    expect(section.compareDocumentPosition(screen.getByTestId('daily-summary-text')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('shows the Challenger line at the top of the recap, and no line (no empty slot) when it had nothing to say', async () => {
    m.getDaily.mockResolvedValue(view(7, { recap: recap({ challenger: { new: 2, proven: 1, retired: 1, spent_usd: 6.4, cap_usd: 25 } }) }))
    const first = renderDaily()
    const section = await screen.findByTestId('daily-recap-section')
    expect(within(section).getByTestId('recap-challenger')).toHaveTextContent('Challenger: 2 new, 1 proven and waiting for you, retired 1 note, $6.40 of $25 used')
    expect(section.querySelector('[data-testid="recap-challenger"]')?.nextElementSibling?.getAttribute('data-testid')).not.toBe('recap-challenger')
    first.unmount()
    m.getDaily.mockResolvedValue(view(7, { recap: recap({ challenger: { new: 0, proven: 0, retired: 0, spent_usd: 3, cap_usd: 25 } }) }))
    renderDaily()
    await screen.findByTestId('daily-recap-section')
    expect(screen.queryByTestId('recap-challenger')).toBeNull()
  })

  it('announces the transcript once', async () => {
    m.getDaily.mockResolvedValue(view(7))
    renderDaily()
    await screen.findByTestId('daily-transcript')
    expect(screen.getAllByLabelText('Transcript').filter((el) => !el.matches('[role=tab]'))).toHaveLength(1)
  })

  it('the history page links back to the repo', async () => {
    renderApp(<DailyPage />, { path: '/r/widgets/dailies', route: '/r/:repo/dailies' })
    expect(await screen.findByRole('button', { name: /Back to widgets/ })).toHaveAttribute('href', '/r/widgets')
  })

  it('shows no recap section for a daily from before the recap', async () => {
    m.getDaily.mockResolvedValue(view(7))
    renderDaily()
    await screen.findByTestId('daily-summary-text')
    expect(screen.queryByTestId('daily-recap-section')).toBeNull()
  })

  it('polls while the summary is written, then shows it', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    m.getDaily
      .mockResolvedValueOnce(view(7, { status: 'summarizing', summary: '', item_list: [] }))
      .mockResolvedValue(view(7))
    renderDaily()
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    expect(screen.getByTestId('daily-summary-generating')).toHaveAttribute('aria-busy', 'true')
    await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
    expect(screen.getByTestId('daily-summary-text')).toBeInTheDocument()
    expect(screen.queryByTestId('daily-summary-generating')).toBeNull()
    expect(m.getDaily).toHaveBeenCalledTimes(2)
  })

  it('shows a failed summary and retries it', async () => {
    m.getDaily.mockResolvedValue(view(7, { status: 'summary_failed', summary: '', error: 'The model timed out', item_list: [] }))
    m.retryDailySummary.mockResolvedValue(view(7, { status: 'summarizing', summary: '', item_list: [] }))
    renderDaily()
    expect(await screen.findByTestId('daily-summary-failed')).toHaveTextContent('The model timed out')
    await userEvent.click(screen.getByRole('button', { name: /try again/i }))
    expect(m.retryDailySummary).toHaveBeenCalledWith('widgets', 7)
    expect(await screen.findByTestId('daily-summary-generating')).toBeInTheDocument()
  })

  it('shows why a retry was refused', async () => {
    m.getDaily.mockResolvedValue(view(7, { status: 'summary_failed', summary: '', error: 'x', item_list: [] }))
    m.retryDailySummary.mockRejectedValue(new HttpError(409, "Claude's usage limit is in effect"))
    renderDaily()
    await userEvent.click(await screen.findByRole('button', { name: /try again/i }))
    expect(await screen.findByTestId('daily-retry-error')).toHaveTextContent('usage limit')
    expect(screen.getByRole('button', { name: /try again/i })).toBeEnabled()
  })

  it('opens the transcript from the failed summary', async () => {
    m.getDaily.mockResolvedValue(view(7, { status: 'summary_failed', summary: '', error: 'x', item_list: [] }))
    renderDaily()
    await userEvent.click(await screen.findByRole('button', { name: /read the transcript/i }))
    expect(screen.getByRole('tab', { name: 'Transcript' })).toHaveAttribute('aria-selected', 'true')
  })

  it('keeps the tab bar after choosing Transcript, so the summary can be reached again', async () => {
    m.getDaily.mockResolvedValue(view(7))
    renderDaily()
    await userEvent.click(await screen.findByRole('tab', { name: 'Transcript' }))
    expect(screen.getByRole('tab', { name: 'Transcript' })).toHaveAttribute('aria-selected', 'true')
    await userEvent.click(screen.getByRole('tab', { name: 'Summary' }))
    expect(screen.getByRole('tab', { name: 'Summary' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('daily-summary-text')).toBeVisible()
  })

  it('moves between tabs with the arrow keys and wires the panel to its tab', async () => {
    m.getDaily.mockResolvedValue(view(7))
    renderDaily()
    const summary = await screen.findByRole('tab', { name: 'Summary' })
    summary.focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: /action items/i })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'daily-tab-items')
  })

  it('keeps the loaded daily when a later refresh fails', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    m.getDaily
      .mockResolvedValueOnce(view(7, { status: 'summarizing', summary: '', item_list: [] }))
      .mockRejectedValue(new HttpError(500, 'boom'))
    renderDaily()
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
    expect(screen.getByTestId('daily-refresh-error')).toBeInTheDocument()
    expect(screen.getByTestId('daily-summary-generating')).toBeInTheDocument()
    expect(screen.queryByTestId('daily-error')).toBeNull()
  })

  it('stops polling a stuck summary after the cap and offers a refresh', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
    m.getDaily.mockResolvedValue(view(7, { status: 'summarizing', summary: '', item_list: [] }))
    renderDaily()
    await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60 * 1000 + 5000) })
    expect(screen.getByTestId('daily-stalled')).toHaveTextContent('Still working')
    const calls = m.getDaily.mock.calls.length
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
    expect(m.getDaily).toHaveBeenCalledTimes(calls)
    await act(async () => { screen.getByRole('button', { name: 'Refresh' }).click() })
    expect(m.getDaily).toHaveBeenCalledTimes(calls + 1)
    expect(screen.queryByTestId('daily-stalled')).toBeNull()
  })

  it('reads a running daily every few seconds, so the stub turns into the result', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    m.getDaily
      .mockResolvedValueOnce(view(7, { status: 'running', state: { status: 'running', speaking: null, waiting_for: [], present: 1 } }))
      .mockResolvedValue(view(7))
    renderDaily()
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    expect(screen.getByTestId('daily-in-progress')).toBeInTheDocument()
    await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
    expect(screen.getByTestId('daily-summary-text')).toBeInTheDocument()
  })

  it('does not say "no items" while the summary is written or after it failed', async () => {
    m.getDaily.mockResolvedValue(view(7, { status: 'summary_failed', summary: '', error: 'x', item_list: [] }))
    renderDaily()
    await userEvent.click(await screen.findByRole('tab', { name: /action items/i }))
    expect(screen.getByTestId('daily-items-failed')).toBeInTheDocument()
    expect(screen.queryByTestId('daily-no-items')).toBeNull()
  })

  it('says so for a daily that does not exist', async () => {
    m.getDaily.mockRejectedValue(new HttpError(404, 'No daily 9'))
    renderDaily(9)
    expect(await screen.findByTestId('daily-missing')).toHaveTextContent('No such daily')
  })

  it('shows an error with retry when the daily cannot be loaded', async () => {
    m.getDaily.mockRejectedValueOnce(new HttpError(500, 'boom')).mockResolvedValue(view(7))
    renderDaily()
    expect(await screen.findByTestId('daily-error')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('daily-summary-text')).toBeInTheDocument()
  })

  it('shows a stub for a daily that is still running', async () => {
    m.getDaily.mockResolvedValue(view(7, { status: 'running', state: { status: 'running', speaking: null, waiting_for: [], present: 1 } }))
    renderDaily()
    expect(await screen.findByTestId('daily-in-progress')).toBeInTheDocument()
  })

  describe('action items', () => {
    const open = async (daily: DailyView = view(7)) => {
      m.getDaily.mockResolvedValue(daily)
      renderDaily()
      return screen.findByTestId('daily-item-a')
    }

    it('keeps an item as a watch item with one tap', async () => {
      const card = await open()
      m.decideDailyItem.mockResolvedValue(item('a', { status: 'watch' }))
      await userEvent.click(within(card).getByRole('button', { name: /keep as watch/i }))
      expect(m.decideDailyItem).toHaveBeenCalledWith('widgets', 7, 'a', { action: 'watch' })
      await waitFor(() => expect(screen.getByTestId('daily-item-a')).toHaveAttribute('data-status', 'watch'))
      expect(within(screen.getByTestId('daily-item-a')).getByTestId('daily-item-state')).toHaveTextContent('Watching')
      expect(within(screen.getByTestId('daily-item-a')).queryByRole('button')).toBeNull()
      expect(screen.getByTestId('daily-item-b')).toHaveAttribute('data-status', 'proposed')
    })

    it('drops an item with one tap', async () => {
      const card = await open()
      m.decideDailyItem.mockResolvedValue(item('a', { status: 'dropped' }))
      await userEvent.click(within(card).getByRole('button', { name: /drop/i }))
      expect(m.decideDailyItem).toHaveBeenCalledWith('widgets', 7, 'a', { action: 'drop' })
      await waitFor(() => expect(screen.getByTestId('daily-item-a')).toHaveTextContent('Dropped'))
    })

    it('asks first on a phone, because a decided item cannot be changed', async () => {
      window.matchMedia = ((q: string) => ({
        matches: q === '(max-width: 767px)', media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
      })) as unknown as typeof window.matchMedia
      const card = await open()
      await userEvent.click(within(card).getByRole('button', { name: /drop/i }))
      expect(m.decideDailyItem).not.toHaveBeenCalled()
      m.decideDailyItem.mockResolvedValue(item('a', { status: 'dropped' }))
      await userEvent.click(await screen.findByTestId('daily-item-confirm-yes'))
      expect(m.decideDailyItem).toHaveBeenCalledWith('widgets', 7, 'a', { action: 'drop' })
      await waitFor(() => expect(screen.getByTestId('daily-item-a')).toHaveTextContent('Dropped'))
    })

    it('shows a failed Drop inside the phone confirm sheet', async () => {
      window.matchMedia = ((q: string) => ({
        matches: q === '(max-width: 767px)', media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
      })) as unknown as typeof window.matchMedia
      const card = await open()
      await userEvent.click(within(card).getByRole('button', { name: /drop/i }))
      m.decideDailyItem.mockRejectedValue(new Error('already decided'))
      await userEvent.click(await screen.findByTestId('daily-item-confirm-yes'))
      expect(await screen.findByTestId('daily-item-confirm-error')).toHaveTextContent('already decided')
    })

    it('creates a ticket on the picked board with the edited title', async () => {
      const card = await open()
      const opened = item('a', { status: 'ticket', ticket: 42, board: 'feat', url: 'https://example.test/42' })
      m.decideDailyItem.mockResolvedValue(opened)
      // a new ticket makes the repo's queries refetch: the server now answers with the decided item
      m.getDaily.mockResolvedValue(view(7, { item_list: [opened, item('b')] }))
      await userEvent.click(within(card).getByRole('button', { name: /create ticket/i }))
      const board = await screen.findByTestId('daily-board')
      expect(board).toHaveTextContent('Bugs')
      await userEvent.click(board)
      expect(screen.queryByRole('option', { name: 'Old' })).toBeNull()
      await userEvent.click(await screen.findByRole('option', { name: 'Features' }))
      const title = screen.getByTestId('daily-ticket-title')
      await userEvent.clear(title)
      await userEvent.type(title, 'Sharper title')
      const dialog = screen.getByRole('dialog')
      await userEvent.click(within(dialog).getByRole('button', { name: 'Create ticket' }))
      await waitFor(() =>
        expect(m.decideDailyItem).toHaveBeenCalledWith('widgets', 7, 'a', { action: 'ticket', board: 'feat', title: 'Sharper title' }),
      )
      await waitFor(() => expect(screen.getByTestId('daily-item-a')).toHaveTextContent('Opened as #42 on feat'))
      await waitFor(() => expect(screen.queryByTestId('daily-board')).toBeNull())
    })

    it('a new ticket refreshes the boards and issues, not every query of the repo', async () => {
      const card = await open()
      m.decideDailyItem.mockResolvedValue(item('a', { status: 'ticket', ticket: 42, board: 'bugs', url: 'https://example.test/42' }))
      const spy = vi.spyOn(QueryClient.prototype, 'invalidateQueries')
      await userEvent.click(within(card).getByRole('button', { name: /create ticket/i }))
      await screen.findByTestId('daily-board')
      await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Create ticket' }))
      await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ['repo', 'widgets', 'issue'] }))
      expect(spy).not.toHaveBeenCalledWith({ queryKey: ['repo', 'widgets'] })
      spy.mockRestore()
    })

    it('keeps the item a proposal and shows the error when it fails', async () => {
      const card = await open()
      m.decideDailyItem.mockRejectedValue(new HttpError(502, 'GitHub is down'))
      await userEvent.click(within(card).getByRole('button', { name: /drop/i }))
      expect(await within(card).findByTestId('daily-item-error')).toHaveTextContent('GitHub is down')
      expect(card).toHaveAttribute('data-status', 'proposed')
      expect(within(card).getByRole('button', { name: /drop/i })).toBeEnabled()
    })

    it('reads the daily again when the item was decided meanwhile (409)', async () => {
      const card = await open()
      m.decideDailyItem.mockRejectedValue(new HttpError(409, 'already decided'))
      m.getDaily.mockResolvedValue(view(7, { item_list: [item('a', { status: 'dropped' }), item('b')] }))
      await userEvent.click(within(card).getByRole('button', { name: /keep as watch/i }))
      await waitFor(() => expect(screen.getByTestId('daily-item-a')).toHaveAttribute('data-status', 'dropped'))
    })
  })
})
