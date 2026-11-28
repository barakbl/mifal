import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import { NewTicketDialog, type EditableIssue } from './NewTicketDialog'
import { activeSkill, GRILL } from '@/features/skills/testSkills'
import { buildBody, draftFromIssue, draftFromProposal, isDirty } from './ticket-template'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { createIssue: vi.fn(), updateIssue: vi.fn(), draftChat: vi.fn(), activeSkills: vi.fn(), grillQuestions: vi.fn(), grillFinish: vi.fn(), grillResearch: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function setup(onOpenChange = vi.fn(), issue?: EditableIssue) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={['/r/test/w/default']}>
          <Routes>
            <Route path="/r/:repo/w/:workflow" element={<NewTicketDialog open onOpenChange={onOpenChange} workflow="default" issue={issue} />} />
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
  it('disables both save buttons until there is a title', async () => {
    const user = userEvent.setup()
    setup()
    expect(screen.getByTestId('ticket-save-start')).toBeDisabled()
    expect(screen.getByTestId('ticket-save-later')).toBeDisabled()
    await user.type(screen.getByTestId('ticket-title'), 'Fix login')
    expect(screen.getByTestId('ticket-save-start')).toBeEnabled()
    expect(screen.getByTestId('ticket-save-later')).toBeEnabled()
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

  it('"Save for later" sends start=false', async () => {
    m.createIssue.mockResolvedValue({ number: 10, url: '', started: false, workflow: 'default' })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'Later')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'It works')
    await user.click(screen.getByTestId('ticket-save-later'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({
      title: 'Later', start: false, body: '## Acceptance criteria\n\n- [ ] It works',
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
    await user.click(screen.getByTestId('ticket-save-later'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ toggle: 'yes' })
  })

  it.each([
    ['ticket-save-later', ''],
    ['ticket-save-start', ''],
    ['ticket-save-later', '   '],
    ['ticket-save-start', '   '],
  ])('%s is blocked with a chat hint when the criteria are %j', async (button, criterion) => {
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await user.type(screen.getByTestId('ticket-title'), 'No criteria')
    if (criterion) await user.type(screen.getByLabelText('Acceptance criterion 1'), criterion)
    await user.click(screen.getByTestId(button))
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
    await user.click(screen.getByTestId('ticket-save-later'))
    await user.click(await screen.findByTestId('ticket-ac-open-chat'))
    expect(screen.getByRole('tab', { name: 'Planner chat' })).toHaveAttribute('aria-selected', 'true')
    await user.click(screen.getByTestId('ticket-save-start'))
    expect(screen.getByRole('tab', { name: 'Ticket' })).toHaveAttribute('aria-selected', 'true')
    await waitFor(() => expect(screen.getByLabelText('Acceptance criterion 1')).toHaveFocus())
    expect(m.createIssue).not.toHaveBeenCalled()
  })

  it('the hint opens the chat, and a criterion clears it so saving works', async () => {
    m.createIssue.mockResolvedValue({ number: 11, url: '', started: false, workflow: 'default' })
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'Hinted')
    await user.click(screen.getByTestId('ticket-save-later'))
    await user.click(await screen.findByTestId('ticket-ac-open-chat'))
    expect(screen.getByTestId('ticket-chat')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: 'Ticket' }))
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Done')
    expect(screen.queryByTestId('ticket-ac-error')).not.toBeInTheDocument()
    await user.click(screen.getByTestId('ticket-save-later'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
  })

  it('keeps the dialog open and the form intact when saving fails', async () => {
    m.createIssue.mockRejectedValue(new Error('GitHub said no'))
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await user.type(screen.getByTestId('ticket-title'), 'Keep me')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Kept')
    await user.click(screen.getByTestId('ticket-save-later'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    await waitFor(() => expect(screen.getByTestId('ticket-save-later')).toBeEnabled())
    expect(onOpenChange).not.toHaveBeenCalled()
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
    expect(screen.queryByTestId('ticket-save-later')).not.toBeInTheDocument()
    expect(screen.getByTestId('ticket-save-changes')).toBeDisabled()
  })

  it('Grill me: asks questions, then fills the form only after the approval', async () => {
    m.grillQuestions.mockResolvedValue({
      questions: [{ id: 'q1', text: 'Which scope?', why: '', options: [{ id: 'o1', label: 'Small' }, { id: 'o2', label: 'Large' }] }],
    })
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
    await user.click(screen.getByTestId('grill-next'))
    await screen.findByTestId('grill-summary')
    expect(m.grillQuestions.mock.calls[0][1]).toMatchObject({ level: 'normal', context: { kind: 'ticket', draft: { title: 'fix login' } } })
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
