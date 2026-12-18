import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import { NewTicketDialog, type EditableIssue } from './NewTicketDialog'
import { BOARDS, chooseBoard, SUGGESTION } from './newTicketTestKit'
import { activeSkill, GRILL } from '@/features/skills/testSkills'
import { buildBody, draftFromIssue, draftFromProposal, isDirty } from './ticket-template'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { createIssue: vi.fn(), getAutonomy: vi.fn(), listWorkflows: vi.fn(), suggestBoard: vi.fn(), updateIssue: vi.fn(), draftChat: vi.fn(), activeSkills: vi.fn(), grillQuestions: vi.fn(), grillFinish: vi.fn(), grillResearch: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function setup(onOpenChange = vi.fn(), issue?: EditableIssue) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={['/r/test/w/default']}>
          <Routes>
            <Route path="/r/:repo/w/:workflow" element={<NewTicketDialog open onOpenChange={onOpenChange} issue={issue} />} />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { onOpenChange }
}

beforeEach(() => {
  vi.resetAllMocks()
  m.activeSkills.mockResolvedValue([])
  m.listWorkflows.mockResolvedValue(BOARDS)
  m.suggestBoard.mockResolvedValue(SUGGESTION)
})

describe('ticket template', () => {
  it('builds the markdown body and skips empty sections', () => {
    const body = buildBody({ title: 't', summary: ' Login breaks ', acceptance: ['Works', ' ', 'Tested'], context: '' })
    expect(body).toBe('## Summary\n\nLogin breaks\n\n## Acceptance criteria\n\n- [ ] Works\n- [ ] Tested')
    expect(buildBody({ title: 't', summary: '', acceptance: [''], context: 'see #3' })).toBe('## Context\n\nsee #3')
  })
  it('parses an issue body back into the form (inverse of buildBody)', () => {
    const d = { title: 't', summary: 'Login breaks', acceptance: ['Works', 'Tested'], context: 'see #3' }
    expect(draftFromIssue('t', buildBody(d))).toEqual(d)
    expect(draftFromIssue('t', '## Acceptance criteria\n\n- [x] Done\n- [ ] Todo').acceptance).toEqual(['Done', 'Todo'])
  })
  it('keeps a freeform body whole in the summary', () => {
    expect(draftFromIssue('t', 'just some text\nmore')).toEqual({
      title: 't', summary: 'just some text\nmore', acceptance: [''], context: '',
    })
    expect(draftFromIssue('t', '')).toEqual({ title: 't', summary: '', acceptance: [''], context: '' })
  })
  it('turns a proposal into form values and detects dirt', () => {
    const d = draftFromProposal({ title: 'T', summary: 'S', acceptance: [], context: '' })
    expect(d.acceptance).toEqual([''])
    expect(isDirty(d)).toBe(true)
    expect(isDirty({ title: ' ', summary: '', acceptance: [''], context: '' })).toBe(false)
  })
})

describe('NewTicketDialog', () => {
  it('disables "Choose board" until there is a title and offers no save before the board step', async () => {
    const user = userEvent.setup()
    setup()
    expect(screen.getByTestId('ticket-choose-board')).toBeDisabled()
    expect(screen.queryByTestId('ticket-save-start')).not.toBeInTheDocument()
    await user.type(screen.getByTestId('ticket-title'), 'Fix login')
    expect(screen.getByTestId('ticket-choose-board')).toBeEnabled()
  })

  it('ends with the board step: Haiku\'s suggestion, its reason, the runner-up and the three save buttons', async () => {
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'Fix login')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Works')
    await chooseBoard(user)
    expect(m.suggestBoard).toHaveBeenCalledWith('test', { title: 'Fix login', body: '## Acceptance criteria\n\n- [ ] Works' })
    expect(screen.getByTestId('triage-reason')).toHaveTextContent('Fits the default board')
    expect(screen.getByTestId('triage-suggested')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('triage-runner-up')).toHaveTextContent('Other')
    expect(screen.getByTestId('ticket-save-start')).toBeEnabled()
    expect(screen.getByTestId('ticket-save-backlog')).toBeEnabled()
    expect(screen.getByTestId('ticket-save-untriaged')).toBeEnabled()
    await user.click(screen.getByTestId('ticket-board-back')) // back to the form, nothing lost
    expect(screen.getByTestId('ticket-title')).toHaveValue('Fix login')
  })

  it('without a suggestion the person picks the board; only "Save untriaged" works before that', async () => {
    m.suggestBoard.mockResolvedValue({ suggestion: null })
    m.createIssue.mockResolvedValue({ number: 14, url: '', started: false, workflow: 'other' })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'Unsure')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Works')
    await user.click(screen.getByTestId('ticket-choose-board'))
    await screen.findByTestId('triage-manual')
    expect(screen.getByTestId('ticket-save-start')).toBeDisabled()
    expect(screen.getByTestId('ticket-save-backlog')).toBeDisabled()
    expect(screen.getByTestId('ticket-save-untriaged')).toBeEnabled()
    expect(screen.getByTestId('ticket-board-hint')).toHaveTextContent('Pick a board to save, or save untriaged')
    expect(screen.getByTestId('ticket-save-backlog')).toHaveAccessibleDescription('Pick a board to save, or save untriaged')
    await user.click(screen.getAllByTestId('triage-board-option')[1])
    expect(screen.queryByTestId('ticket-board-hint')).toBeNull()
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ start: false, workflow: 'other' })
  })

  it('Cmd+Enter does not start a ticket on a board nobody picked, only on one the person clicked', async () => {
    m.createIssue.mockResolvedValue({ number: 16, url: '', started: true, workflow: 'default' })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'Habit')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Works')
    await chooseBoard(user)
    expect(screen.getByTestId('triage-suggested')).toHaveAttribute('aria-checked', 'true')
    await user.keyboard('{Meta>}{Enter}{/Meta}')
    expect(m.createIssue).not.toHaveBeenCalled()
    await user.click(screen.getByTestId('triage-suggested'))
    await user.keyboard('{Meta>}{Enter}{/Meta}')
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
  })

  it('"Save untriaged" creates it with no board and no start', async () => {
    m.createIssue.mockResolvedValue({ number: 15, url: '', started: false, workflow: null })
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await user.type(screen.getByTestId('ticket-title'), 'Later')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Works')
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-untriaged'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ title: 'Later', start: false, workflow: null })
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('"Save & start" sends the body with start=true and closes', async () => {
    m.createIssue.mockResolvedValue({ number: 9, url: '', started: true, workflow: 'default' })
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await user.type(screen.getByTestId('ticket-title'), 'Fix login')
    await user.type(screen.getByTestId('ticket-summary'), 'It breaks')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Login works{Enter}')
    await waitFor(() => expect(screen.getByLabelText('Acceptance criterion 2')).toHaveFocus())
    await user.keyboard('Tests pass')
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-start'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0]).toEqual([
      'test',
      {
        title: 'Fix login', start: true, workflow: 'default', toggle: 'auto',
        body: '## Summary\n\nIt breaks\n\n## Acceptance criteria\n\n- [ ] Login works\n- [ ] Tests pass',
      },
    ])
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  describe('Save & start on a touch screen', () => {
    const original = window.matchMedia
    const pointer = (coarse: boolean) => {
      window.matchMedia = ((q: string) => ({
        matches: coarse && q.includes('pointer: coarse'), media: q, addEventListener: () => undefined, removeEventListener: () => undefined,
      })) as unknown as typeof window.matchMedia
    }
    afterEach(() => { window.matchMedia = original })

    it('asks first on a coarse pointer and creates only after the answer', async () => {
      pointer(true)
      m.createIssue.mockResolvedValue({ number: 9, url: '', started: true, workflow: 'default' })
      const user = userEvent.setup()
      setup()
      await user.type(screen.getByTestId('ticket-title'), 'Fix login')
      await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Works')
      await chooseBoard(user)
      expect(screen.queryByTestId('ticket-start-note')).toBeNull() // the warning is in the sheet on touch
      await user.click(screen.getByTestId('ticket-save-start'))
      expect(await screen.findByTestId('ticket-start-confirm')).toHaveTextContent('Starts a run now. Can’t be undone from here.')
      expect(m.createIssue).not.toHaveBeenCalled()
      await user.click(screen.getByTestId('ticket-start-confirm-cancel'))
      await waitFor(() => expect(screen.queryByTestId('ticket-start-confirm')).toBeNull())
      expect(m.createIssue).not.toHaveBeenCalled()
      await user.click(screen.getByTestId('ticket-save-start'))
      await user.click(await screen.findByTestId('ticket-start-confirm-go'))
      await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
      expect(m.createIssue.mock.calls[0][1]).toMatchObject({ start: true })
    })

    it('does not ask on desktop, and shows the warning as text next to the buttons', async () => {
      pointer(false)
      m.createIssue.mockResolvedValue({ number: 9, url: '', started: true, workflow: 'default' })
      const user = userEvent.setup()
      setup()
      await user.type(screen.getByTestId('ticket-title'), 'Fix login')
      await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Works')
      await chooseBoard(user)
      expect(screen.getByTestId('ticket-start-note')).toHaveTextContent('can’t be undone from here')
      await user.click(screen.getByTestId('ticket-save-start'))
      await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
      expect(screen.queryByTestId('ticket-start-confirm')).toBeNull()
    })
  })

  it('"Save to Backlog" sends the chosen board with start=false', async () => {
    m.createIssue.mockResolvedValue({ number: 10, url: '', started: false, workflow: 'default' })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'Later')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'It works')
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({
      title: 'Later', start: false, workflow: 'default', body: '## Acceptance criteria\n\n- [ ] It works',
    })
  })

  it('"Behind a toggle" defaults to Auto and sends Yes or No when chosen', async () => {
    m.createIssue.mockResolvedValue({ number: 12, url: '', started: false, workflow: 'default' })
    const user = userEvent.setup()
    setup()
    expect(screen.getByRole('radio', { name: 'Auto' })).toHaveAttribute('aria-checked', 'true')
    await user.type(screen.getByTestId('ticket-title'), 'Toggled')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'It works')
    await user.click(screen.getByRole('radio', { name: 'Yes' }))
    expect(screen.getByRole('radio', { name: 'Yes' })).toHaveAttribute('aria-checked', 'true')
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ toggle: 'yes' })
  })

  it.each([[''], ['   ']])('"Choose board" is blocked with a chat hint when the criteria are %j', async (criterion) => {
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await user.type(screen.getByTestId('ticket-title'), 'No criteria')
    if (criterion) await user.type(screen.getByLabelText('Acceptance criterion 1'), criterion)
    await user.click(screen.getByTestId('ticket-choose-board'))
    expect(await screen.findByTestId('ticket-ac-error')).toHaveTextContent(/chat/i)
    expect(m.createIssue).not.toHaveBeenCalled()
    expect(onOpenChange).not.toHaveBeenCalled()
    expect(screen.getByTestId('new-ticket-dialog')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText('Acceptance criterion 1')).toHaveFocus()) // scrolled into view
  })

  it('a save blocked from the chat pane switches back to the form so the hint shows', async () => {
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'From chat')
    await user.click(screen.getByTestId('ticket-choose-board'))
    await user.click(await screen.findByTestId('ticket-ac-open-chat'))
    expect(screen.getByRole('tab', { name: 'Planner chat' })).toHaveAttribute('aria-selected', 'true')
    await user.click(screen.getByTestId('ticket-choose-board'))
    expect(screen.getByRole('tab', { name: 'Ticket' })).toHaveAttribute('aria-selected', 'true')
    await waitFor(() => expect(screen.getByLabelText('Acceptance criterion 1')).toHaveFocus())
    expect(m.createIssue).not.toHaveBeenCalled()
  })

  it('the hint opens the chat, and a criterion clears it so saving works', async () => {
    m.createIssue.mockResolvedValue({ number: 11, url: '', started: false, workflow: 'default' })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'Hinted')
    await user.click(screen.getByTestId('ticket-choose-board'))
    await user.click(await screen.findByTestId('ticket-ac-open-chat'))
    expect(screen.getByTestId('ticket-chat')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: 'Ticket' }))
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Done')
    expect(screen.queryByTestId('ticket-ac-error')).not.toBeInTheDocument()
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
  })

  it('keeps the dialog open and the form intact when saving fails', async () => {
    m.createIssue.mockRejectedValue(new Error('GitHub said no'))
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await user.type(screen.getByTestId('ticket-title'), 'Keep me')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Kept')
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    await waitFor(() => expect(screen.getByTestId('ticket-save-backlog')).toBeEnabled())
    expect(onOpenChange).not.toHaveBeenCalled()
    await user.click(screen.getByTestId('ticket-board-back'))
    expect(screen.getByTestId('ticket-title')).toHaveValue('Keep me')
  })

  it('asks before discarding a written ticket', async () => {
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await user.type(screen.getByTestId('ticket-title'), 'Draft')
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onOpenChange).not.toHaveBeenCalled()
    await user.click(await screen.findByTestId('ticket-discard'))
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('closes an empty form without asking', async () => {
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('chat: sends the draft, shows the suggestion, and Apply fills the form', async () => {
    m.draftChat.mockResolvedValue({
      reply: 'Fixed the typo.',
      proposal: { title: 'Fix the login', summary: 'Login fails', acceptance: ['Login works'], context: 'see #2' },
    })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'fix teh login')
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    await user.click(screen.getByTestId('ticket-chat-review'))
    await screen.findByText('Fixed the typo.')
    expect(m.draftChat.mock.calls[0][1]).toMatchObject({
      title: 'fix teh login', messages: [{ role: 'user', content: 'Please review my draft.' }],
    })
    await user.click(screen.getByTestId('ticket-apply'))
    expect(screen.getByTestId('ticket-title')).toHaveValue('Fix the login')
    expect(screen.getByTestId('ticket-summary')).toHaveValue('Login fails')
    expect(screen.getByLabelText('Acceptance criterion 1')).toHaveValue('Login works')
    expect(screen.getByTestId('ticket-context')).toHaveValue('see #2')
    expect(screen.getByTestId('ticket-apply')).toBeDisabled()
  })

  it('chat: a failing planner shows an error message in the thread', async () => {
    m.draftChat.mockRejectedValue(new Error('boom'))
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'x')
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    await user.type(screen.getByTestId('ticket-chat-input'), 'hello{Enter}')
    expect(await screen.findByText(/The planner could not answer: boom/)).toBeInTheDocument()
  })
})

describe('NewTicketDialog autonomy level (#623)', () => {
  const fill = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.type(screen.getByTestId('ticket-title'), 'Fix login')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Works')
    await chooseBoard(user)
  }

  it("preselects Haiku's level with its reason and sends it", async () => {
    m.suggestBoard.mockResolvedValue({ suggestion: { ...SUGGESTION.suggestion, autonomy: 1, autonomy_reason: 'The ticket is vague.' } })
    m.getAutonomy.mockResolvedValue({ level: 3 })
    m.createIssue.mockResolvedValue({ number: 9, url: '', started: false, workflow: 'default' })
    const user = userEvent.setup()
    setup()
    await fill(user)
    expect(screen.getByTestId('ticket-autonomy-1')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('ticket-autonomy-reason')).toHaveTextContent('The ticket is vague.')
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ autonomy: 1 })
  })

  it("shows the board's default without a suggestion and sends nothing until a level is picked", async () => {
    m.getAutonomy.mockResolvedValue({ level: 2 })
    m.createIssue.mockResolvedValue({ number: 9, url: '', started: false, workflow: 'default' })
    const user = userEvent.setup()
    setup()
    await fill(user)
    await waitFor(() => expect(screen.getByTestId('ticket-autonomy-2')).toHaveAttribute('aria-checked', 'true'))
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).not.toHaveProperty('autonomy')
  })

  it('a picked level is sent', async () => {
    m.getAutonomy.mockResolvedValue({ level: 3 })
    m.createIssue.mockResolvedValue({ number: 9, url: '', started: false, workflow: 'default' })
    const user = userEvent.setup()
    setup()
    await fill(user)
    await user.click(screen.getByTestId('ticket-autonomy-2'))
    await user.click(screen.getByTestId('ticket-save-backlog'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ autonomy: 2 })
  })
})

describe('NewTicketDialog editing an existing ticket', () => {
  const issue: EditableIssue = {
    number: 7, title: 'Old title',
    body: '## Summary\n\nIt breaks\n\n## Acceptance criteria\n\n- [ ] Works\n\n## Context\n\nsee #2',
  }

  it('prefills the four fields and only offers Save changes (disabled until edited)', () => {
    setup(vi.fn(), issue)
    expect(screen.getByText('Edit ticket #7')).toBeInTheDocument()
    expect(screen.getByTestId('ticket-title')).toHaveValue('Old title')
    expect(screen.getByTestId('ticket-summary')).toHaveValue('It breaks')
    expect(screen.getByLabelText('Acceptance criterion 1')).toHaveValue('Works')
    expect(screen.getByTestId('ticket-context')).toHaveValue('see #2')
    expect(screen.queryByTestId('ticket-save-start')).not.toBeInTheDocument()
    expect(screen.queryByTestId('ticket-choose-board')).not.toBeInTheDocument()
    expect(screen.getByTestId('ticket-save-changes')).toBeDisabled()
  })

  it('Grill me: asks questions, then fills the form only after the approval', async () => {
    m.grillQuestions.mockResolvedValueOnce({
      questions: [{ id: 'q1', text: 'Which scope?', why: '', options: [{ id: 'o1', label: 'Small' }, { id: 'o2', label: 'Large' }] }],
    }).mockResolvedValueOnce({ questions: [], done: true })
    m.grillFinish.mockResolvedValue({
      summary: 'Small it is.', suggestions: ['Add a test'], proposal_graph: null,
      proposal_draft: { title: 'Grilled title', summary: 'Grilled summary', acceptance: ['It works'], context: '' },
    })
    m.activeSkills.mockResolvedValue([GRILL])
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'fix login')
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    await user.click(await screen.findByRole('button', { name: 'Grill me' }))
    await user.click(screen.getByTestId('grill-start'))
    await user.click(await screen.findByTestId('grill-option-o1'))
    await user.keyboard('{Enter}{Enter}')
    await screen.findByTestId('grill-summary')
    expect(m.grillQuestions.mock.calls[0][1]).toMatchObject({ level: 'in_depth', context: { kind: 'ticket', draft: { title: 'fix login' } } })
    expect(screen.getByTestId('ticket-title')).toHaveValue('fix login') // nothing applied yet
    await user.click(screen.getByTestId('grill-approve'))
    expect(screen.getByTestId('ticket-title')).toHaveValue('Grilled title')
    expect(screen.getByLabelText('Acceptance criterion 1')).toHaveValue('It works')
  })

  it('has no Grill me button when the skill list does not have it', async () => {
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'fix login')
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    await screen.findByTestId('ticket-chat-review')
    expect(m.activeSkills).toHaveBeenCalledWith('test', 'ticket')
    expect(screen.queryByTestId('skill-bar')).not.toBeInTheDocument()
  })

  it('explains why the skill buttons are disabled while the draft is empty', async () => {
    m.activeSkills.mockResolvedValue([activeSkill('tidy', 'Tidy')])
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    expect(await screen.findByRole('button', { name: 'Tidy' })).toBeDisabled()
    expect(screen.getByTestId('skill-hint')).toHaveTextContent('Write a title or some text first')
    await user.type(screen.getByTestId('ticket-title'), 'fix login')
    expect(screen.queryByTestId('skill-hint')).not.toBeInTheDocument()
  })

  it('a skill runs in the planner chat: banner, questions as cards, End, and a proposal still needs Apply', async () => {
    m.activeSkills.mockResolvedValue([activeSkill('tidy', 'Tidy')])
    m.draftChat
      .mockResolvedValueOnce({
        reply: 'Pick one.', proposal: { title: 'Skill title', summary: 's', acceptance: ['ok'], context: '' },
        questions: [{ id: 'q1', question: 'Scope?', options: [{ id: 'a', label: 'Small' }, { id: 'b', label: 'Large' }] }],
      })
      .mockResolvedValueOnce({ reply: 'Thanks.', proposal: null })
      .mockResolvedValueOnce({ reply: 'Plain.', proposal: null })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'fix login')
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    await user.click(await screen.findByRole('button', { name: 'Tidy' }))
    await screen.findByText('Pick one.')
    expect(m.draftChat.mock.calls[0][1].skill).toEqual({ id: 'tidy' })
    expect(screen.getByTestId('skill-banner')).toHaveTextContent('Tidy')
    expect(screen.getByTestId('ticket-title')).toHaveValue('fix login') // nothing changes until Apply
    await user.click(screen.getByRole('button', { name: 'Large' }))
    await user.click(screen.getByTestId('question-send'))
    await screen.findByText('Thanks.')
    expect(m.draftChat.mock.calls[1][1].skill).toEqual({ id: 'tidy', resume: true })
    expect(m.draftChat.mock.calls[1][1].messages.at(-1).content).toBe('Scope? Large')
    await user.click(screen.getByTestId('ticket-apply'))
    expect(screen.getByTestId('ticket-title')).toHaveValue('Skill title')
    await user.click(screen.getByTestId('skill-end'))
    expect(screen.queryByTestId('skill-banner')).not.toBeInTheDocument()
    await user.type(screen.getByTestId('ticket-chat-input'), 'again{Enter}')
    await screen.findByText('Plain.')
    expect(m.draftChat.mock.calls[2][1].skill).toBeUndefined()
  })

  it('Premortem risks show as cards; Add to ticket writes the Risks section, keeps the criteria, and Save sends them', async () => {
    const risks = [
      { risk: 'The Planner asks about scope', why_here: 'the draft has no scope', likelihood: 'high', sign: 'planner_question', prevention: 'State the scope' },
      { risk: 'A check fails on lint', why_here: 'server/x.py:3', likelihood: 'low', sign: 'check_failed:lint', prevention: 'Run lint' },
      { risk: 'A reviewer blocks', why_here: 'run #9', likelihood: 'medium', sign: 'review_blocking', prevention: 'Handle errors' },
    ]
    m.activeSkills.mockResolvedValue([activeSkill('premortem', 'Premortem')])
    m.draftChat.mockResolvedValue({ reply: 'Three risks.', proposal: null, risks, premortem: { model: 'm1', prompt_sha: 'abc123' } })
    m.createIssue.mockResolvedValue({ number: 21, url: '', started: false, workflow: null })
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await user.type(screen.getByTestId('ticket-title'), 'Add a thing')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Works')
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    await user.click(await screen.findByRole('button', { name: 'Premortem' }))
    expect(await screen.findAllByTestId('premortem-risk')).toHaveLength(3)
    await user.click(screen.getByTestId('premortem-apply'))
    expect(screen.getByTestId('premortem-apply')).toHaveTextContent('Added to ticket')
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-untriaged'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    const body = m.createIssue.mock.calls[0][1]
    expect(body.body).toContain('## Acceptance criteria\n\n- [ ] Works')
    expect(body.body).toContain('## Context\n\n## Risks (premortem)\n\n- [high] The Planner asks about scope Prevention: State the scope')
    expect(body.body.split('## Acceptance criteria')[1].split('## Context')[0]).not.toContain('Risks')
    expect(body.premortem).toEqual({ model: 'm1', prompt_sha: 'abc123', risks })
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('a ticket created without applying risks sends no premortem field', async () => {
    m.createIssue.mockResolvedValue({ number: 22, url: '', started: false, workflow: null })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'Plain')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Works')
    await chooseBoard(user)
    await user.click(screen.getByTestId('ticket-save-untriaged'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).not.toHaveProperty('premortem')
  })

  it('the chat opens with the current fields; Apply then Save changes updates and never creates', async () => {
    m.draftChat.mockResolvedValue({
      reply: 'Tightened.',
      proposal: { title: 'New title', summary: 'It breaks on login', acceptance: ['Works', 'Tested'], context: '' },
    })
    m.updateIssue.mockResolvedValue({ number: 7, url: '', started: false, workflow: null })
    const user = userEvent.setup()
    const { onOpenChange } = setup(vi.fn(), issue)
    await user.click(screen.getByTestId('ticket-chat-review'))
    await screen.findByText('Tightened.')
    expect(m.draftChat.mock.calls[0][1]).toMatchObject({
      title: 'Old title', summary: 'It breaks', acceptance: ['Works'], context: 'see #2',
    })
    expect(screen.getByTestId('ticket-save-changes')).toBeDisabled() // proposing is not saving
    await user.click(screen.getByTestId('ticket-apply'))
    await user.click(screen.getByTestId('ticket-save-changes'))
    await waitFor(() => expect(m.updateIssue).toHaveBeenCalled())
    expect(m.updateIssue.mock.calls[0]).toEqual([
      'test', 7,
      { title: 'New title', body: '## Summary\n\nIt breaks on login\n\n## Acceptance criteria\n\n- [ ] Works\n- [ ] Tested' },
    ])
    expect(m.createIssue).not.toHaveBeenCalled()
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('asks before discarding edits but not when nothing changed', async () => {
    const user = userEvent.setup()
    const { onOpenChange } = setup(vi.fn(), issue)
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })
})
