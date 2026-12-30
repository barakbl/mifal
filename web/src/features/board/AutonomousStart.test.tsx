import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api, HttpError } from '@/lib/api/client'
import { checksOf } from '@/features/umbrella/fixtures'
import { NewTicketDialog } from './NewTicketDialog'
import { startBlocked } from './AutonomousStart'
import { newTask } from './ticket-template'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getFeatures: vi.fn(), getStartChecks: vi.fn(), startAutonomous: vi.fn(), listWorkflows: vi.fn(), suggestBoard: vi.fn(), createIssue: vi.fn(), createIssues: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const toggles = (state: 'on' | 'off') => ({ toggles: [{ name: 'mifal-1522-autonomous-umbrella', state }], new: [] })

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>
}

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={['/r/test/w/default']}>
          <Routes><Route path="/r/:repo/*" element={<><NewTicketDialog open onOpenChange={vi.fn()} /><Where /></>} /></Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

const goAutonomous = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(await screen.findByTestId('ticket-mode-autonomous'))
  await screen.findByTestId('autonomous-start')
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getFeatures.mockResolvedValue(toggles('on'))
  m.getStartChecks.mockResolvedValue(checksOf())
  m.listWorkflows.mockResolvedValue([])
})

describe('the choice', () => {
  it('is not there while the toggle is off, so nobody can set it', async () => {
    m.getFeatures.mockResolvedValue(toggles('off'))
    setup()
    await screen.findByTestId('ticket-title')
    await waitFor(() => expect(m.getFeatures).toHaveBeenCalled())
    expect(screen.queryByTestId('ticket-mode')).toBeNull()
  })

  it('is a second choice at the top of the window, and Tasks stays as it was', async () => {
    const user = userEvent.setup()
    setup()
    expect(await screen.findByTestId('ticket-mode')).toBeInTheDocument()
    await user.type(screen.getByTestId('ticket-title'), 'A typed title')
    await goAutonomous(user)
    expect(screen.queryByTestId('ticket-chat-toggle')).toBeNull()
    await user.click(screen.getByTestId('ticket-mode-tasks'))
    expect(screen.getByTestId('ticket-title')).toHaveValue('A typed title') // what was typed stays
  })
})

describe('closing with a goal', () => {
  it('Escape on the Tasks tab asks before it drops a goal typed in the Autonomous tab', async () => {
    const user = userEvent.setup()
    setup()
    await goAutonomous(user)
    await user.type(screen.getByTestId('auto-goal'), 'Notes can be moved')
    await user.click(screen.getByTestId('ticket-mode-tasks'))
    await user.keyboard('{Escape}')
    expect(await screen.findByText('Discard this ticket?')).toBeInTheDocument()
  })
})

describe('the start window', () => {
  it('shows the goal, the optional tickets, the limit and the checks, and the board', async () => {
    const user = userEvent.setup()
    setup()
    await goAutonomous(user)
    expect(screen.getByTestId('auto-goal')).toBeInTheDocument()
    expect(screen.getByTestId('auto-limit')).toHaveValue(150)
    expect(screen.getByTestId('auto-add-ticket')).toBeInTheDocument()
    expect(screen.queryByTestId('ticket-form')).toBeNull() // tickets start closed
    expect(await screen.findByTestId('auto-board')).toHaveTextContent('Development board')
    expect(await screen.findAllByTestId(/^check-/)).toHaveLength(3)
  })

  it('a red check says what to do and blocks Start with the reason', async () => {
    const user = userEvent.setup()
    m.getStartChecks.mockResolvedValue(checksOf(true))
    setup()
    await goAutonomous(user)
    await user.type(screen.getByTestId('auto-goal'), 'Notes can be moved')
    expect(await screen.findByTestId('check-base_green')).toHaveTextContent('What to do: fix main, then start again')
    expect(screen.getByTestId('auto-start')).toBeDisabled()
    expect(screen.getByTestId('auto-blocked')).toHaveTextContent('fix main, then start again')
  })

  it('Start needs a goal and a sane limit', async () => {
    const user = userEvent.setup()
    setup()
    await goAutonomous(user)
    await screen.findAllByTestId(/^check-/)
    expect(screen.getByTestId('auto-blocked')).toHaveTextContent('Write the goal')
    await user.type(screen.getByTestId('auto-goal'), 'Goal')
    expect(screen.getByTestId('auto-start')).toBeEnabled()
    await user.clear(screen.getByTestId('auto-limit'))
    expect(screen.getByTestId('auto-start')).toBeDisabled()
    await user.type(screen.getByTestId('auto-limit'), '99999')
    expect(screen.getByTestId('auto-blocked')).toHaveTextContent('at most $10000')
  })

  it('starts with the goal, the limit and the tickets, then goes to the umbrella’s page', async () => {
    const user = userEvent.setup()
    m.startAutonomous.mockResolvedValue({ umbrella: 80, contract_ticket: 83, tickets: [81], branch: 'mifal/umbrella-80', limit_usd: 200, created: true, warning: null, run_seq: 2 })
    setup()
    await goAutonomous(user)
    await user.type(screen.getByTestId('auto-goal'), 'Notes can be moved')
    await user.clear(screen.getByTestId('auto-limit'))
    await user.type(screen.getByTestId('auto-limit'), '200')
    await user.click(screen.getByTestId('auto-add-ticket'))
    const form = await screen.findByTestId('ticket-form')
    await user.type(within(form).getByTestId('ticket-title'), 'Move in the store')
    expect(await screen.findByTestId('auto-blocked')).toHaveTextContent('needs a title and one acceptance criterion')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'The store can move a note')
    await waitFor(() => expect(screen.getByTestId('auto-start')).toBeEnabled())
    await user.click(screen.getByTestId('auto-start'))
    await waitFor(() => expect(m.startAutonomous).toHaveBeenCalled())
    const [repo, body] = m.startAutonomous.mock.calls[0]
    expect(repo).toBe('test')
    expect(body).toMatchObject({ goal: 'Notes can be moved', limit_usd: 200 })
    expect(body.new_tickets).toHaveLength(1)
    expect(body.new_tickets[0]).toMatchObject({ title: 'Move in the store', blocked_by: [] })
    expect(body.new_tickets[0].body).toContain('The store can move a note')
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/r/test/runs/80/2'))
  })

  it('a refusal stays in the window with the checks it brings', async () => {
    const user = userEvent.setup()
    const red = checksOf(true).checks
    m.startAutonomous.mockRejectedValue(new HttpError(409, 'error: 1 of 3 checks failed. next: fix it and start again', { reason: 'checks_failed', checks: red }))
    setup()
    await goAutonomous(user)
    await user.type(screen.getByTestId('auto-goal'), 'Goal')
    await screen.findAllByTestId(/^check-/)
    await user.click(screen.getByTestId('auto-start'))
    expect(await screen.findByTestId('check-base_green')).toHaveAttribute('data-ok', 'false')
    expect(screen.getByTestId('autonomous-start')).toBeInTheDocument()
    expect(screen.getByTestId('auto-goal')).toHaveValue('Goal')
  })

  it('shows a refusal that is not a check in the window', async () => {
    const user = userEvent.setup()
    m.startAutonomous.mockRejectedValue(new HttpError(502, 'error: GitHub refused the new issue. next: start again with the same goal and tickets', {}))
    setup()
    await goAutonomous(user)
    await user.type(screen.getByTestId('auto-goal'), 'Goal')
    await screen.findAllByTestId(/^check-/)
    await user.click(screen.getByTestId('auto-start'))
    expect(await screen.findByTestId('auto-refusal')).toHaveTextContent('start again with the same goal')
  })

  it('closing the last ticket closes the section', async () => {
    const user = userEvent.setup()
    setup()
    await goAutonomous(user)
    await user.click(screen.getByTestId('auto-add-ticket'))
    await screen.findByTestId('ticket-form')
    await user.click(within(screen.getByTestId('task-tabs')).getByRole('button', { name: /close/i }))
    expect(screen.queryByTestId('ticket-form')).toBeNull()
    expect(screen.getByTestId('auto-add-ticket')).toBeInTheDocument()
  })
})

describe('startBlocked', () => {
  const ok = { goal: 'g', limit: '150', tasks: [], ticketsOpen: false, checks: checksOf().checks, checksError: false }
  it('says nothing when all is well, and the first problem otherwise', () => {
    expect(startBlocked(ok)).toBe('')
    expect(startBlocked({ ...ok, goal: ' ' })).toMatch(/goal/)
    expect(startBlocked({ ...ok, limit: '0' })).toMatch(/limit/)
    expect(startBlocked({ ...ok, ticketsOpen: true, tasks: [newTask()] })).toMatch(/Ticket 1/)
    expect(startBlocked({ ...ok, checks: undefined })).toMatch(/Checking/)
    expect(startBlocked({ ...ok, checksError: true })).toMatch(/could not be read/)
  })
})
