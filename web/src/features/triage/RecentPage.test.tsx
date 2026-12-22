import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { makeRecent, makeTicket, makeTriage } from './fixtures'
import RecentPage from './RecentPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getTriage: vi.fn(), undoTriage: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo({ id: 'widgets', name: 'Widgets' })]))
})
afterEach(() => vi.useRealTimers())

const open = (search = '') => renderApp(<RecentPage />, { path: `/triage/recent${search}`, route: '/triage/recent' })

describe('Recently triaged: closed tickets', () => {
  it('a ticket closed from Triage can be undone, which reopens it', async () => {
    m.getTriage.mockResolvedValue(makeTriage([], [makeRecent({ number: 5, board: null, priority: null, labels: [], via: 'closed' })]))
    m.undoTriage.mockResolvedValue({ number: 5, state: 'untriaged' })
    open()
    const row = await screen.findByTestId('recent-row')
    expect(within(row).getByTestId('recent-via')).toHaveTextContent('closed from Triage')
    await userEvent.click(within(row).getByTestId('undo-button'))
    await waitFor(() => expect(m.undoTriage).toHaveBeenCalledWith('widgets', 5))
  })
})

describe('Recently triaged', () => {
  it('first use: explains the undo window and links back to the list', async () => {
    m.getTriage.mockResolvedValue(makeTriage([]))
    open()
    const empty = await screen.findByTestId('recent-empty')
    expect(empty).toHaveTextContent('Nothing triaged yet')
    expect(empty).toHaveTextContent('10 minutes')
    expect(screen.getByTestId('recent-go-list')).toHaveAttribute('href', '/triage')
    expect(screen.queryByTestId('recent-all-repos')).not.toBeInTheDocument()
  })

  it('?repo= filters the list, and the tabs and the empty state keep it', async () => {
    m.getTriage.mockResolvedValue(makeTriage([]))
    open('?repo=widgets')
    const empty = await screen.findByTestId('recent-empty')
    await waitFor(() => expect(empty).toHaveTextContent('Nothing triaged in Widgets yet')) // the filter empties it: say so
    expect(screen.getByTestId('recent-all-repos')).toHaveAttribute('href', '/triage/recent')
    expect(m.getTriage).toHaveBeenCalledWith({ repo: 'widgets' })
    expect(screen.getByTestId('recent-go-list')).toHaveAttribute('href', '/triage?repo=widgets')
    expect(screen.getByTestId('triage-tab-list')).toHaveAttribute('href', '/triage?repo=widgets')
    expect(screen.getByTestId('triage-tab-recent')).toHaveAttribute('href', '/triage/recent?repo=widgets')
  })

  it('populated: one layout for every row, a full-width control each (undo, expired, moved on) and the undoable count on the tab', async () => {
    m.getTriage.mockResolvedValue(makeTriage([makeTicket()], [
      makeRecent({ number: 1, seconds_left: 540 }),
      makeRecent({ number: 2, undo_available: false, seconds_left: 0, undo_blocked: 'the undo window has passed' }),
      makeRecent({ number: 3, undo_available: false, seconds_left: 300, undo_blocked: 'a run started' }),
    ]))
    open()
    const rows = await screen.findAllByTestId('recent-row')
    expect(rows).toHaveLength(3)
    for (const r of rows) {
      const b = within(r).getByTestId('undo-button')
      expect(b.className).toContain('w-full')
    }
    expect(within(rows[0]).getByTestId('undo-left')).toHaveTextContent('9 min left')
    expect(within(rows[0]).getByTestId('undo-button')).toBeEnabled()
    expect(within(rows[1]).getByTestId('undo-button')).toBeDisabled()
    expect(within(rows[1]).getByTestId('undo-button')).toHaveTextContent('Undo expired')
    expect(within(rows[2]).getByTestId('undo-button')).toHaveTextContent('Moved on')
    expect(within(rows[2]).getByTestId('undo-button').closest('[data-hint]')).toHaveAccessibleDescription('a run started')
    expect(screen.getByTestId('recent-tab-count')).toHaveTextContent('1')
    expect(within(rows[0]).getByText('mobile')).toBeInTheDocument()
    expect(within(rows[0]).getByText('Normal')).toBeInTheDocument()
  })

  it('a ticket decided on the board shows "via board" and has no Undo (#522)', async () => {
    m.getTriage.mockResolvedValue(makeTriage([], [
      makeRecent({ number: 4, via: 'board', undo_available: false, seconds_left: 0, undo_blocked: 'decided on the board' }),
    ]))
    open()
    const row = await screen.findByTestId('recent-row')
    expect(within(row).getByTestId('recent-via')).toHaveTextContent('via board')
    expect(within(row).queryByTestId('undo-button')).toBeNull()
    expect(within(row).getByTestId('recent-no-undo')).toHaveTextContent('Decided on the board, nothing to undo')
  })

  it('counts "N min left" down live and turns into "Undo expired" when the window closes', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    vi.setSystemTime(new Date('2026-12-08T10:30:00Z'))
    m.getTriage.mockResolvedValue(makeTriage([], [makeRecent({ seconds_left: 300 })]))
    open()
    const left = await screen.findByTestId('undo-left')
    expect(left).toHaveTextContent('5 min left')
    await act(async () => { vi.advanceTimersByTime(2 * 60_000 + 1_000) })
    expect(screen.getByTestId('undo-left')).toHaveTextContent('3 min left')
    await act(async () => { vi.advanceTimersByTime(3 * 60_000) })
    expect(screen.queryByTestId('undo-left')).toBeNull()
    expect(screen.getByTestId('undo-button')).toHaveTextContent('Undo expired')
    expect(screen.getByTestId('undo-button')).toBeDisabled()
  })

  it('undo in progress disables the control; a failure says why and offers Retry undo', async () => {
    m.getTriage.mockResolvedValue(makeTriage([], [makeRecent()]))
    let reject: (e: unknown) => void = () => {}
    m.undoTriage.mockReturnValueOnce(new Promise((_, rej) => { reject = rej }))
    open()
    await userEvent.click(await screen.findByTestId('undo-button'))
    const busy = await screen.findByText('Undoing…')
    expect(busy.closest('button')).toBeDisabled()
    expect(m.undoTriage).toHaveBeenCalledWith('widgets', 21)
    await act(async () => reject(new HttpError(409, 'moved', { reason: 'moved_on' })))
    expect(await screen.findByTestId('undo-error')).toHaveTextContent(/Undo failed\. The ticket has moved on/)
    expect(screen.getByTestId('recent-row')).toHaveAttribute('data-state', 'failed')
    const retry = screen.getByTestId('undo-button')
    expect(retry).toHaveTextContent('Retry undo')
    m.undoTriage.mockResolvedValueOnce({})
    await userEvent.click(retry)
    await waitFor(() => expect(m.undoTriage).toHaveBeenCalledTimes(2))
  })

  it('shows an error with Retry when the list cannot load', async () => {
    m.getTriage.mockRejectedValueOnce(new HttpError(500, 'boom'))
    open()
    expect(await screen.findByTestId('recent-error')).toHaveTextContent('boom')
    m.getTriage.mockResolvedValue(makeTriage([], [makeRecent()]))
    await userEvent.click(screen.getByRole('button', { name: /Retry/ }))
    expect(await screen.findAllByTestId('recent-row')).toHaveLength(1)
  })
})
