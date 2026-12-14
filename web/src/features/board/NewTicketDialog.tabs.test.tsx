import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import { NewTicketDialog } from './NewTicketDialog'
import { BOARDS, chooseBoard, SUGGESTION } from './newTicketTestKit'
import { newTask, tasksFromSplit, wouldCycle } from './ticket-template'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { createIssue: vi.fn(), listWorkflows: vi.fn(), suggestBoard: vi.fn(), createIssues: vi.fn(), updateIssue: vi.fn(), draftChat: vi.fn(), grillQuestions: vi.fn(), grillFinish: vi.fn(), grillResearch: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function setup(onOpenChange = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={['/r/test/w/default']}>
          <Routes>
            <Route path="/r/:repo/w/:workflow" element={<NewTicketDialog open onOpenChange={onOpenChange} />} />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { onOpenChange }
}

const tabs = () => within(screen.getByRole('tablist', { name: 'Tasks' })).getAllByRole('tab')

async function fillTask(user: ReturnType<typeof userEvent.setup>, title: string, criterion: string) {
  await user.type(screen.getByTestId('ticket-title'), title)
  await user.type(screen.getByLabelText('Acceptance criterion 1'), criterion)
}

const SPLIT = [
  { title: 'Backend API', summary: 's1', acceptance: ['API works'], context: '', blocked_by: [] },
  { title: 'Web screen', summary: 's2', acceptance: ['Screen works'], context: '', blocked_by: [0] },
]

beforeEach(() => {
  vi.resetAllMocks()
  m.listWorkflows.mockResolvedValue(BOARDS)
  m.suggestBoard.mockResolvedValue(SUGGESTION)
})

describe('task tab helpers', () => {
  it('maps split indexes to tab ids and ignores bad ones', () => {
    const [a, b] = tasksFromSplit([{ ...SPLIT[0], blocked_by: [0, 5] }, SPLIT[1]])
    expect(a.blockedBy).toEqual([])
    expect(b.blockedBy).toEqual([a.id])
  })

  it('detects a loop through other tasks', () => {
    const a = newTask()
    const b = { ...newTask(), blockedBy: [a.id] }
    const c = { ...newTask(), blockedBy: [b.id] }
    expect(wouldCycle([a, b, c], a.id, c.id)).toBe(true) // c waits on b waits on a
    expect(wouldCycle([a, b, c], c.id, a.id)).toBe(false)
    expect(wouldCycle([a, b, c], a.id, a.id)).toBe(true)
  })
})

describe('NewTicketDialog tabs', () => {
  it('opens with one tab, no close button and no blocked-by; a single save is the same payload as before', async () => {
    m.createIssue.mockResolvedValue({ number: 9, url: '', started: false, workflow: 'default' })
    const user = userEvent.setup()
    setup()
    expect(tabs()).toHaveLength(1)
    expect(screen.queryByRole('button', { name: /^Close Task/ })).not.toBeInTheDocument()
    expect(screen.queryByTestId('ticket-blocked-by')).not.toBeInTheDocument()
    await fillTask(user, 'Solo', 'Works')
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toEqual({
      title: 'Solo', start: false, workflow: 'default', toggle: 'auto', body: '## Acceptance criteria\n\n- [ ] Works',
    })
    expect(m.createIssues).not.toHaveBeenCalled()
  })

  it('+ adds a tab, x closes it, and the last tab cannot be closed', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('task-add'))
    expect(tabs().map((t) => t.textContent)).toEqual(['Task 1', 'Task 2'])
    await user.click(screen.getByRole('button', { name: 'Close Task 2' }))
    expect(tabs()).toHaveLength(1)
    expect(screen.queryByRole('button', { name: /^Close Task/ })).not.toBeInTheDocument()
  })

  it('blocked-by lists the other tabs and disables options that would loop', async () => {
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'First')
    await user.click(screen.getByTestId('task-add'))
    await user.type(screen.getByTestId('ticket-title'), 'Second')
    // Second is blocked by First
    await user.click(screen.getByRole('checkbox', { name: '1. First' }))
    expect(screen.getByRole('checkbox', { name: '1. First' })).toBeChecked()
    // First cannot now be blocked by Second
    await user.click(tabs()[0])
    const second = screen.getByRole('checkbox', { name: /Second/ })
    expect(second).toBeDisabled()
    expect(second).not.toBeChecked()
  })

  it('closing a tab removes links to it', async () => {
    m.createIssues.mockResolvedValue({ items: [], umbrella: null, umbrella_error: null })
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('task-add'))
    await user.click(screen.getByTestId('task-add'))
    await user.click(screen.getByRole('checkbox', { name: 'Task 1' }))
    await user.click(tabs()[0]) // the empty first tab closes without asking
    await user.click(screen.getByTestId('task-close'))
    expect(tabs()).toHaveLength(2)
    expect(screen.queryByText('Close this task?')).toBeNull()
    await user.click(tabs()[1])
    expect(screen.getByRole('checkbox', { name: 'Task 1' })).not.toBeChecked() // the old Task 2; the link to the closed tab is gone
  })

  it('closing a filled-in tab asks first', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('task-add'))
    await user.type(screen.getByTestId('ticket-title'), 'Keep me')
    await user.click(screen.getByTestId('task-close'))
    expect(await screen.findByText('Close this task?')).toBeInTheDocument()
    await user.click(screen.getByTestId('task-close-confirm'))
    await waitFor(() => expect(tabs()).toHaveLength(1))
  })

  it('the tabs are a roving tablist that arrow keys move through', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('task-add'))
    expect(tabs().map((t) => t.getAttribute('tabindex'))).toEqual(['-1', '0'])
    tabs()[1].focus()
    await user.keyboard('{ArrowLeft}')
    expect(tabs()[0]).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', tabs()[0].id)
  })

  it('the chat suggests a split and accepting adds a tab per task with blocked-by mapped', async () => {
    m.draftChat.mockResolvedValue({ reply: 'Two scopes.', proposal: null, split: SPLIT })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'Big thing')
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    await user.click(screen.getByTestId('ticket-chat-review'))
    const card = await screen.findByTestId('ticket-split')
    expect(card).toHaveTextContent('Split into 2 tasks')
    await user.click(screen.getByTestId('ticket-split-apply'))
    expect(tabs().map((t) => t.textContent)).toEqual(['1. Backend API', '2. Web screen'])
    expect(screen.getByTestId('ticket-title')).toHaveValue('Backend API')
    await user.click(tabs()[1])
    expect(screen.getByTestId('ticket-title')).toHaveValue('Web screen')
    expect(screen.getByRole('checkbox', { name: '1. Backend API' })).toBeChecked()
    expect(screen.getByTestId('ticket-split-apply')).toBeDisabled()
  })

  it('no split card when the planner does not suggest one', async () => {
    m.draftChat.mockResolvedValue({ reply: 'Fine.', proposal: null })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'Small')
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    await user.click(screen.getByTestId('ticket-chat-review'))
    await screen.findByText('Fine.')
    expect(screen.queryByTestId('ticket-split')).not.toBeInTheDocument()
  })

  it('saving several tasks calls the batch with the tab keys and closes', async () => {
    m.createIssues.mockResolvedValue({
      items: [{ key: 't', number: 5, url: '', started: true, error: null, warning: null }],
      umbrella: { number: 7, url: '', started: false, workflow: 'default' }, umbrella_error: null,
    })
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await fillTask(user, 'One', 'A')
    await user.click(screen.getByTestId('task-add'))
    await fillTask(user, 'Two', 'B')
    await user.click(screen.getByRole('checkbox', { name: '1. One' }))
    await chooseBoard(user)
    expect(m.suggestBoard.mock.calls[0][1].title).toBe('One (+1)') // one board for all the tasks
    expect(screen.getByTestId('ticket-save-start')).toHaveTextContent('Save 2 & start')
    await user.click(screen.getByTestId('ticket-save-start'))
    await waitFor(() => expect(m.createIssues).toHaveBeenCalled())
    const body = m.createIssues.mock.calls[0][1]
    expect(body).toMatchObject({ start: true, workflow: 'default', toggle: 'auto' })
    expect(body.tasks.map((t: { title: string }) => t.title)).toEqual(['One', 'Two'])
    expect(body.tasks[0].blocked_by).toEqual([])
    expect(body.tasks[1].blocked_by).toEqual([body.tasks[0].key])
    expect(m.createIssue).not.toHaveBeenCalled()
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('a task without a criterion blocks the save and opens its tab', async () => {
    const user = userEvent.setup()
    setup()
    await fillTask(user, 'One', 'A')
    await user.click(screen.getByTestId('task-add'))
    await user.type(screen.getByTestId('ticket-title'), 'Two')
    await user.click(tabs()[0])
    await user.click(screen.getByTestId('ticket-choose-board'))
    expect(m.createIssues).not.toHaveBeenCalled()
    expect(screen.getByTestId('ticket-title')).toHaveValue('Two') // jumped to the invalid tab
    expect(screen.getByTestId('ticket-ac-error')).toBeInTheDocument()
  })

  it('a partial failure keeps the failed tab, reports the created ones and drops links to them', async () => {
    m.createIssues.mockImplementation(async (_repo: string, body: { tasks: { key: string }[] }) => ({
      items: [
        { key: body.tasks[0].key, number: 11, url: '', started: false, error: null, warning: null },
        { key: body.tasks[1].key, number: null, url: '', started: false, error: 'GitHub refused', warning: null },
      ],
      umbrella: null, umbrella_error: null,
    }))
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await fillTask(user, 'One', 'A')
    await user.click(screen.getByTestId('task-add'))
    await fillTask(user, 'Two', 'B')
    await user.click(screen.getByRole('checkbox', { name: '1. One' }))
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-backlog'))
    const report = await screen.findByTestId('ticket-save-report')
    expect(report).toHaveTextContent('#11')
    expect(report).toHaveTextContent('Two: GitHub refused')
    expect(tabs().map((t) => t.textContent)).toEqual(['1. Two'])
    expect(screen.getByTestId('ticket-title')).toHaveValue('Two')
    expect(onOpenChange).not.toHaveBeenCalledWith(false)
  })

  it('an umbrella failure keeps the dialog open with the created numbers and a Close button', async () => {
    m.createIssues.mockImplementation(async (_repo: string, body: { tasks: { key: string }[] }) => ({
      items: body.tasks.map((t, i) => ({ key: t.key, number: 21 + i, url: '', started: false, error: null, warning: null })),
      umbrella: null, umbrella_error: 'GitHub refused the umbrella',
    }))
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await fillTask(user, 'One', 'A')
    await user.click(screen.getByTestId('task-add'))
    await fillTask(user, 'Two', 'B')
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-backlog'))
    const report = await screen.findByTestId('ticket-save-report')
    expect(report).toHaveTextContent('#21, #22')
    expect(report).toHaveTextContent('The umbrella issue has a problem: GitHub refused the umbrella')
    expect(onOpenChange).not.toHaveBeenCalledWith(false)
    expect(screen.getByTestId('ticket-choose-board')).toBeDisabled() // saving again would duplicate the tasks
    await user.click(screen.getByTestId('ticket-save-report-close'))
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('a retry sends the numbers of the tasks already created as blockers', async () => {
    m.createIssues
      .mockImplementationOnce(async (_repo: string, body: { tasks: { key: string }[] }) => ({
        items: [
          { key: body.tasks[0].key, number: 11, url: '', started: false, error: null, warning: null },
          { key: body.tasks[1].key, number: null, url: '', started: false, error: 'GitHub refused', warning: null },
          { key: body.tasks[2].key, number: null, url: '', started: false, error: 'GitHub refused', warning: null },
        ],
        umbrella: null, umbrella_error: null,
      }))
      .mockImplementation(async (_repo: string, body: { tasks: { key: string }[] }) => ({
        items: body.tasks.map((t, i) => ({ key: t.key, number: 30 + i, url: '', started: false, error: null, warning: null })),
        umbrella: null, umbrella_error: null,
      }))
    const user = userEvent.setup()
    setup()
    await fillTask(user, 'One', 'A')
    await user.click(screen.getByTestId('task-add'))
    await fillTask(user, 'Two', 'B')
    await user.click(screen.getByRole('checkbox', { name: '1. One' }))
    await user.click(screen.getByTestId('task-add'))
    await fillTask(user, 'Three', 'C')
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await screen.findByTestId('ticket-save-report')
    expect(tabs().map((t) => t.textContent)).toEqual(['1. Two', '2. Three'])
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await waitFor(() => expect(m.createIssues).toHaveBeenCalledTimes(2))
    const retry = m.createIssues.mock.calls[1][1]
    expect(retry.tasks.map((t: { title: string }) => t.title)).toEqual(['Two', 'Three'])
    expect(retry.tasks[0].blocked_by_issues).toEqual([11])
    expect(retry.tasks[1].blocked_by_issues).toEqual([])
  })

  it('asks before discarding several tabs even when they are empty', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('task-add'))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(await screen.findByText('Discard these tasks?')).toBeInTheDocument()
  })
})
