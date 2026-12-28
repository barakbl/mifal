import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { NetLoopState } from '@/lib/api/types'
import FindingsPage from './FindingsPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getNetLoop: vi.fn(), fileNetBugTicket: vi.fn(), decideNetDeadCode: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const state = (over: Partial<NetLoopState> = {}): NetLoopState => ({
  issue: 7, stop: { state: 'running', reason: '' }, gauges: { surface: null, reach: null, mutation: null }, spent_usd: 0,
  rounds: [], children: [], paused_reason: null, survivors: [], weak: [], check_step: null, user_paused: false, next_step: '', measuring: false, missing: [], programs: [], measured_on: '', result_sent: false,
  bugs: [], dead_code: [], uncovered: [], unavailable: {}, round_open: false, ...over,
})
const bug = (id: string, ticket: number | null = null) => ({ id, scenario: `scenario ${id}`, observed: `observed ${id}`, why: `why ${id}`, ticket })
const dead = (id: string, status: 'waiting' | 'confirmed' | 'rejected' = 'waiting') => ({ id, file: `src/${id}.py`, lines: [3, 4], reason: `reason ${id}`, status })

const render = () => renderApp(<FindingsPage />, { path: '/r/widgets/net/7/findings', route: '/r/:repo/net/:issue/findings' })

describe('FindingsPage', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks() })

  it('says there is nothing to review (R17)', async () => {
    m.getNetLoop.mockResolvedValue(state())
    render()
    expect(await screen.findByTestId('findings-empty')).toHaveTextContent('Nothing to review')
  })

  it('lists the suspected bugs with their evidence and files a ticket (R18)', async () => {
    m.getNetLoop.mockResolvedValue(state({ bugs: [bug('b1'), bug('b2')] }))
    m.fileNetBugTicket.mockResolvedValue(state({ bugs: [bug('b1', 31), bug('b2')] }))
    render()
    expect(await screen.findByTestId('bug-b1')).toHaveTextContent('observed b1')
    expect(screen.getByTestId('bug-b1')).toHaveTextContent('why b1')
    await userEvent.click(screen.getByTestId('bug-ticket-b1'))
    expect(m.fileNetBugTicket).toHaveBeenCalledWith('widgets', 7, 'b1')
    expect(await screen.findByTestId('bug-ticket-link-b1')).toHaveTextContent('#31')
    expect(screen.queryByTestId('bug-ticket-b1')).toBeNull()
    await waitFor(() => expect(screen.getByTestId('bug-ticket-link-b1')).toHaveFocus())
    expect(screen.getByTestId('bug-ticket-b2')).toBeEnabled()
  })

  it('a second click keeps the first row button disabled while it saves', async () => {
    m.getNetLoop.mockResolvedValue(state({ bugs: [bug('b1'), bug('b2')] }))
    m.fileNetBugTicket.mockReturnValue(new Promise(() => {}))
    render()
    await userEvent.click(await screen.findByTestId('bug-ticket-b1'))
    await userEvent.click(screen.getByTestId('bug-ticket-b2'))
    await waitFor(() => expect(m.fileNetBugTicket).toHaveBeenCalledTimes(2))
    expect(screen.getByTestId('bug-ticket-b1')).toBeDisabled()
    expect(screen.getByTestId('bug-ticket-b2')).toBeDisabled()
  })

  it('re-enables the first row when it fails after a second click', async () => {
    m.getNetLoop.mockResolvedValue(state({ bugs: [bug('b1'), bug('b2')] }))
    let fail: (e: Error) => void = () => {}
    m.fileNetBugTicket.mockReturnValueOnce(new Promise((_, rej) => { fail = rej })).mockReturnValue(new Promise(() => {}))
    render()
    await userEvent.click(await screen.findByTestId('bug-ticket-b1'))
    await userEvent.click(screen.getByTestId('bug-ticket-b2'))
    await waitFor(() => expect(m.fileNetBugTicket).toHaveBeenCalledTimes(2))
    fail(new Error('boom'))
    await waitFor(() => expect(screen.getByTestId('bug-ticket-b1')).toBeEnabled())
    expect(screen.getByTestId('bug-ticket-b2')).toBeDisabled()
  })

  it('confirms dead code (R19)', async () => {
    m.getNetLoop.mockResolvedValue(state({ dead_code: [dead('d1'), dead('d2')] }))
    m.decideNetDeadCode.mockResolvedValue(state({ dead_code: [dead('d1', 'confirmed'), dead('d2')] }))
    render()
    await userEvent.click(await screen.findByTestId('dead-confirm-d1'))
    expect(m.decideNetDeadCode).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByTestId('dead-decision-ok'))
    expect(m.decideNetDeadCode).toHaveBeenCalledWith('widgets', 7, 'd1', 'confirm')
    expect(await screen.findByTestId('dead-status-d1')).toHaveTextContent('Confirmed dead')
    expect(screen.queryByTestId('dead-confirm-d1')).toBeNull()
    expect(screen.getByTestId('dead-confirm-d2')).toBeInTheDocument()
  })

  it('a rejection reopens the gap (R19)', async () => {
    m.getNetLoop.mockResolvedValue(state({ dead_code: [dead('d1')] }))
    m.decideNetDeadCode.mockResolvedValue(state({ dead_code: [dead('d1', 'rejected')] }))
    render()
    await userEvent.click(await screen.findByTestId('dead-reject-d1'))
    expect(await screen.findByTestId('dead-decision-dialog')).toHaveTextContent('starts gap work')
    await userEvent.click(screen.getByTestId('dead-decision-ok'))
    expect(m.decideNetDeadCode).toHaveBeenCalledWith('widgets', 7, 'd1', 'reject')
    expect(await screen.findByTestId('dead-status-d1')).toHaveTextContent('Reopened as a gap')
    await waitFor(() => expect(screen.getByTestId('dead-status-d1')).toHaveFocus())
  })

  it('cancelling the confirm step does not call the API', async () => {
    m.getNetLoop.mockResolvedValue(state({ dead_code: [dead('d1')] }))
    render()
    await userEvent.click(await screen.findByTestId('dead-reject-d1'))
    await userEvent.click(await screen.findByTestId('dead-decision-cancel'))
    expect(m.decideNetDeadCode).not.toHaveBeenCalled()
    expect(screen.getByTestId('dead-status-d1')).toHaveTextContent('Waiting for you')
    expect(screen.getByTestId('dead-status-d1').className).toContain('text-status-warn-text')
  })

  it('disables only the row being saved', async () => {
    m.getNetLoop.mockResolvedValue(state({ dead_code: [dead('d1'), dead('d2')] }))
    m.decideNetDeadCode.mockReturnValue(new Promise(() => {}))
    render()
    await userEvent.click(await screen.findByTestId('dead-confirm-d1'))
    await userEvent.click(await screen.findByTestId('dead-decision-ok'))
    await waitFor(() => expect(screen.getByTestId('dead-confirm-d1')).toBeDisabled())
    expect(screen.getByTestId('dead-reject-d1')).toBeDisabled()
    expect(screen.getByTestId('dead-confirm-d2')).toBeEnabled()
  })

  it('shows an error with a retry', async () => {
    m.getNetLoop.mockRejectedValueOnce(new HttpError(404, 'gone')).mockResolvedValue(state())
    render()
    expect(await screen.findByTestId('findings-error')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /retry|try again/i }))
    expect(await screen.findByTestId('findings-empty')).toBeInTheDocument()
  })
})
