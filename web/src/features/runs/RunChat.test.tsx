import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import { activeSkill, GRILL } from '@/features/skills/testSkills'
import { RunChat } from './RunChat'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { runChat: vi.fn(), activeSkills: vi.fn(), retryIssue: vi.fn(), createIssue: vi.fn(), createIdea: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

async function openChat(onSelectSeq = vi.fn()) {
  renderWithProviders(<RunChat ticket="42" seq={1} onSelectSeq={onSelectSeq} />)
  await userEvent.click(screen.getByTestId('run-chat-open'))
  return onSelectSeq
}
async function say(text: string) {
  await userEvent.type(screen.getByLabelText('Message'), text)
  await userEvent.click(screen.getByLabelText('Send'))
}

describe('RunChat', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    m.activeSkills.mockResolvedValue([])
  })

  it('sends the conversation and shows the reply', async () => {
    m.runChat.mockResolvedValueOnce({ reply: 'The coder step failed.', actions: [] })
    await openChat()
    await say('what failed?')
    expect(await screen.findByText('The coder step failed.')).toBeInTheDocument()
    expect(m.runChat).toHaveBeenCalledWith('test', '42', 1, { messages: [{ role: 'user', content: 'what failed?' }] })
    m.runChat.mockResolvedValueOnce({ reply: 'More.', actions: [] })
    await say('and then?')
    await screen.findByText('More.')
    expect(m.runChat.mock.calls[1][3].messages.map((x: { role: string }) => x.role)).toEqual(['user', 'assistant', 'user'])
  })

  it('has "Save as idea" on the reply only, with the run as its source', async () => {
    m.createIdea.mockResolvedValue({ idea: { id: 5 }, suggested_tags: [] })
    m.runChat.mockResolvedValueOnce({ reply: 'The coder step failed.', actions: [] })
    await openChat()
    await say('what failed?')
    await screen.findByText('The coder step failed.')
    expect(screen.getAllByTestId('save-as-idea')).toHaveLength(1)
    await userEvent.click(screen.getByTestId('save-as-idea'))
    await waitFor(() => expect(m.createIdea).toHaveBeenCalledWith('test', { text: 'The coder step failed.', source_kind: 'run', source_detail: 'run #42 · chat' }))
  })

  it('has "Publish as page" on the reply, not on the user message or an error', async () => {
    m.runChat.mockResolvedValueOnce({ reply: 'The coder step failed.', actions: [] })
    await openChat()
    await say('what failed?')
    await screen.findByText('The coder step failed.')
    expect(screen.getAllByTestId('message-actions')).toHaveLength(1)
    m.runChat.mockRejectedValueOnce(new Error('boom'))
    await say('again')
    await screen.findByText('boom')
    expect(screen.getAllByTestId('message-actions')).toHaveLength(1)
  })

  it('shows no skill buttons without active skills', async () => {
    await openChat()
    await screen.findByLabelText('Message')
    expect(m.activeSkills).toHaveBeenCalledWith('test', 'run')
    expect(screen.queryByTestId('skill-bar')).not.toBeInTheDocument()
  })

  it('runs a skill: sends it with every turn, shows the banner and question cards, and End unloads it', async () => {
    m.activeSkills.mockResolvedValue([GRILL, activeSkill('tidy', 'Tidy')])
    m.runChat
      .mockResolvedValueOnce({ reply: 'Question time.', actions: [], questions: [{ id: 'q1', question: 'Which step?', options: [{ id: 'a', label: 'Coder' }] }] })
      .mockResolvedValueOnce({ reply: 'Got it.', actions: [] })
      .mockResolvedValueOnce({ reply: 'Plain.', actions: [] })
    await openChat()
    await userEvent.click(await screen.findByRole('button', { name: 'Grill me with notes' }))
    await userEvent.type(screen.getByLabelText('Notes for Grill me'), 'focus on cost')
    await userEvent.click(screen.getByRole('button', { name: 'Run Grill me' }))
    expect(await screen.findByText('Question time.')).toBeInTheDocument()
    expect(m.runChat.mock.calls[0][3]).toEqual({
      messages: [{ role: 'user', content: 'Start the Grill me skill.\n\nNotes: focus on cost' }],
      skill: { id: 'grill-me', args: 'focus on cost' },
    })
    expect(screen.getByTestId('skill-banner')).toHaveTextContent('Grill me')
    await userEvent.click(screen.getByRole('button', { name: 'Coder' }))
    await userEvent.click(screen.getByTestId('question-send'))
    await screen.findByText('Got it.')
    expect(m.runChat.mock.calls[1][3].skill).toEqual({ id: 'grill-me', resume: true })
    await userEvent.click(screen.getByTestId('skill-end'))
    expect(screen.queryByTestId('skill-banner')).not.toBeInTheDocument()
    await say('and now?')
    await screen.findByText('Plain.')
    expect(m.runChat.mock.calls[2][3].skill).toBeUndefined()
  })

  it('a refused skill is ended with a note, and a failed answer keeps the cards and picks', async () => {
    m.activeSkills.mockResolvedValue([GRILL])
    m.runChat
      .mockResolvedValueOnce({ reply: 'Question time.', actions: [], questions: [{ id: 'q1', question: 'Which step?', options: [{ id: 'a', label: 'Coder' }] }] })
      .mockRejectedValueOnce(new Error('boom'))
      .mockRejectedValueOnce(new HttpError(409, 'off', { reason: 'skill_refused' }))
    await openChat()
    await userEvent.click(await screen.findByRole('button', { name: 'Grill me' }))
    await screen.findByText('Question time.')
    await userEvent.click(screen.getByRole('button', { name: 'Coder' }))
    await userEvent.click(screen.getByTestId('question-send'))
    await screen.findByText('boom')
    expect(screen.getByRole('button', { name: 'Coder' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByTestId('question-send'))
    expect(await screen.findByText('The Grill me skill is no longer available and was ended.')).toBeInTheDocument()
    expect(screen.queryByTestId('skill-banner')).not.toBeInTheDocument()
  })

  it('starting another skill replaces the loaded one', async () => {
    m.activeSkills.mockResolvedValue([GRILL, activeSkill('tidy', 'Tidy')])
    m.runChat.mockResolvedValue({ reply: 'ok', actions: [] })
    await openChat()
    await userEvent.click(await screen.findByRole('button', { name: 'Grill me' }))
    await screen.findByText('ok')
    await userEvent.click(screen.getByRole('button', { name: 'Tidy' }))
    await waitFor(() => expect(m.runChat).toHaveBeenCalledTimes(2))
    expect(m.runChat.mock.calls[1][3].skill).toEqual({ id: 'tidy' })
    expect(screen.getByTestId('skill-banner')).toHaveTextContent('Tidy')
  })

  it('confirming a retry calls retryIssue and switches to the new run', async () => {
    m.runChat.mockResolvedValue({ reply: 'Retry?', actions: [{ type: 'retry', mode: 'resume', from_seq: null }] })
    m.retryIssue.mockResolvedValue({ seq: 2 })
    const onSelectSeq = await openChat()
    await say('retry it')
    expect(m.retryIssue).not.toHaveBeenCalled() // nothing runs before the click
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(m.retryIssue).toHaveBeenCalledWith('test', 42, { mode: 'resume' }))
    await waitFor(() => expect(onSelectSeq).toHaveBeenCalledWith(2))
    expect(await screen.findByText('Run 2 queued')).toBeInTheDocument()
  })

  const replaceThenOpen = async () => {
    m.runChat.mockResolvedValue({ reply: 'Retry?', actions: [{ type: 'retry', mode: 'scratch', from_seq: null }] })
    m.retryIssue
      .mockRejectedValueOnce(new HttpError(409, 'This replaces the work on PR #3', { reason: 'replaces_pr', pr: 3 }))
      .mockResolvedValue({ seq: 2 })
    await openChat()
    await say('start over')
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }))
    await screen.findByTestId('replace-dialog')
  }

  it('a scratch retry that would replace an open PR asks: Start over confirms', async () => {
    await replaceThenOpen()
    await userEvent.click(screen.getByTestId('replace-confirm'))
    await waitFor(() => expect(m.retryIssue).toHaveBeenLastCalledWith('test', 42, { mode: 'scratch', confirm_replace: true }))
  })

  it('a scratch retry that would replace an open PR asks: Continue resumes', async () => {
    await replaceThenOpen()
    await userEvent.click(screen.getByTestId('replace-continue'))
    await waitFor(() => expect(m.retryIssue).toHaveBeenLastCalledWith('test', 42, { mode: 'resume' }))
  })

  it('a scratch retry that would replace an open PR asks: Cancel sends nothing', async () => {
    await replaceThenOpen()
    await userEvent.click(screen.getByTestId('replace-cancel'))
    expect(m.retryIssue).toHaveBeenCalledTimes(1)
  })

  it('confirming a ticket creates a backlog issue', async () => {
    m.runChat.mockResolvedValue({ reply: 'Ticket?', actions: [{ type: 'open_ticket', title: 'Research: why', body: 'dig' }] })
    m.createIssue.mockResolvedValue({ number: 7, url: 'https://example.invalid/7', started: false, workflow: null })
    await openChat()
    await say('open a ticket')
    await userEvent.click(await screen.findByRole('button', { name: 'Open ticket' }))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalledWith('test', { title: 'Research: why', body: 'dig', start: false }))
    expect(await screen.findByText('Opened #7')).toBeInTheDocument()
  })

  it('a research run offers research suggestions and creates a ticket from a proposal', async () => {
    m.runChat.mockResolvedValue({ reply: 'Two tickets.', actions: [{ type: 'open_ticket', title: 'Adopt tokens', body: 'context' }] })
    m.createIssue.mockResolvedValue({ number: 9, url: 'https://example.invalid/9', started: false, workflow: null })
    renderWithProviders(<RunChat ticket="42" seq={1} onSelectSeq={vi.fn()} research />)
    await userEvent.click(screen.getByRole('button', { name: /Chat about this research/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Create tickets from this research' }))
    expect(await screen.findByText('Create a ticket')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Open ticket' }))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalledWith('test', { title: 'Adopt tokens', body: 'context', start: false }))
  })

  it('dismissing an action does nothing', async () => {
    m.runChat.mockResolvedValue({ reply: 'Retry?', actions: [{ type: 'retry', mode: 'scratch', from_seq: null }] })
    await openChat()
    await say('retry')
    await userEvent.click(await screen.findByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByTestId('run-chat-action-retry')).not.toBeInTheDocument()
    expect(m.retryIssue).not.toHaveBeenCalled()
  })

  it('shows an error when the chat fails, and a failed action stays retryable', async () => {
    m.runChat.mockRejectedValueOnce(new Error('The orchestrator could not answer'))
    await openChat()
    await say('hi')
    expect(await screen.findByRole('alert')).toHaveTextContent('could not answer')
    m.runChat.mockResolvedValueOnce({ reply: 'Retry?', actions: [{ type: 'retry', mode: 'resume', from_seq: null }] })
    m.retryIssue.mockRejectedValueOnce(new Error('only failed runs can be retried'))
    await say('retry')
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('only failed runs can be retried')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeEnabled()
  })
})
