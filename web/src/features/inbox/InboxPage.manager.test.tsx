import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { makeAttention, makeItem } from './fixtures'
import InboxPage from './InboxPage'
import { resetManagerChatHistory } from './ManagerChat'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn(), applyManagerOption: vi.fn(), dismissManagerProblem: vi.fn(), promoteManagerAction: vi.fn(), managerChat: vi.fn(), managerAct: vi.fn(), listRepos: vi.fn(), getCoderModelPreset: vi.fn(), getModelEstimate: vi.fn(), answerReview: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  resetManagerChatHistory()
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getCoderModelPreset.mockRejectedValue(new HttpError(409, 'not waiting'))
})

const suggestion = () =>
  makeItem({
    id: 'mg', kind: 'manager', action: 'manager_apply', issue_number: 7, title: 'Broken build', problem_key: 'k1',
    summary: 'The tests timed out; it looks transient.',
    options: [
      { index: 0, label: 'Resume the run', why: 'Continues at the failed step.', action: 'resume', recommended: true },
      { index: 1, label: 'Send back to the Coder', why: 'Asks the Coder to look.', action: 'send_back', recommended: false },
    ],
  })
const open = () => renderApp(<InboxPage />, { path: '/inbox', route: '/inbox' })

describe('InboxPage manager suggestions', () => {
  it('shows the analysis, one button per option with the recommended one marked, and Dismiss', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    open()
    const row = within(await screen.findByTestId('inbox-row'))
    expect(row.getByTestId('inbox-summary')).toHaveTextContent('The tests timed out; it looks transient.')
    expect(row.getByTestId('inbox-kind')).toHaveTextContent('Manager suggests')
    const options = row.getAllByTestId('manager-option')
    expect(options.map((o) => o.textContent)).toEqual(['Resume the run', 'Send back to the Coder'])
    expect(options[0]).toHaveAttribute('data-recommended', 'true')
    expect(options[1]).not.toHaveAttribute('data-recommended')
    expect(row.getAllByTestId('manager-why')[0]).toHaveTextContent('Recommended. Continues at the failed step.')
    expect(row.getByTestId('manager-dismiss')).toHaveTextContent('Dismiss')
    for (const b of [...options, row.getByTestId('manager-dismiss')]) expect(b.className).toContain('w-full')
  })

  it('shows the forecast as one line under the recommended option, and none without it', async () => {
    m.getAttention.mockResolvedValue(makeAttention([{ ...suggestion(), forecast: "Expect within 20 min: the PR's checks start" }]))
    const { unmount } = open()
    const row = within(await screen.findByTestId('inbox-row'))
    const line = row.getByTestId('manager-forecast')
    expect(line).toHaveTextContent("Expect within 20 min: the PR's checks start")
    expect(line.closest('[data-testid="manager-options"] > div')?.querySelector('[data-recommended="true"]')).not.toBeNull() // the recommended option's own row
    unmount()
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    open()
    await screen.findByTestId('inbox-row')
    expect(screen.queryByTestId('manager-forecast')).toBeNull()
  })

  it('shows the review card parts from the API: cause chip, cost line and the usual-choice hint', async () => {
    m.getAttention.mockResolvedValue(makeAttention([{ ...suggestion(), cause: 'skill', usual_choice: 'You picked Merge anyway in 3 of the last 4' }]))
    m.getCoderModelPreset.mockRejectedValue(new Error('no'))
    open()
    const row = within(await screen.findByTestId('inbox-row'))
    expect(row.getByTestId('review-card-cause')).toHaveTextContent('Needs a stronger Coder')
    expect(row.getByTestId('review-card-usual')).toHaveTextContent('You picked Merge anyway in 3 of the last 4')
    expect(row.getAllByTestId('inbox-summary')).toHaveLength(1)
  })

  it('Send back to the Coder: opens in place, switches to Opus and answers coder', async () => {
    m.getAttention.mockResolvedValue(makeAttention([{ ...suggestion(), options: [
      { index: 0, label: 'Resume the run', why: 'Continues.', action: 'resume', recommended: false },
      { index: 1, label: 'Send back to the Coder', why: 'One more round.', action: 'send_back', recommended: true, note: 'Fix the empty list' },
    ] }]))
    const est = { from_usd: 0.7, to_usd: 3.1, basis: 'history', from_samples: 30, to_samples: 30, cheaper: false }
    m.getCoderModelPreset.mockResolvedValue({ preset: { model: 'sonnet', effort: 'medium' }, why: 'Try again', current: { model: 'sonnet', effort: 'medium' }, estimate: est })
    m.getModelEstimate.mockResolvedValue(est)
    m.answerReview.mockResolvedValue({})
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Send back to the Coder for #7', expanded: false }))
    expect(await screen.findByTestId('review-card-note')).toHaveValue('Fix the empty list')
    await userEvent.click(screen.getByTestId('review-card-model-opus'))
    await userEvent.click(screen.getByTestId('review-card-send-button'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('widgets', 7, { answers: ['coder'], note: 'Fix the empty list', model: 'opus', effort: 'medium' }))
    expect(m.applyManagerOption).not.toHaveBeenCalled()
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Sent #7 back to the Coder')
  })

  it('an option calls the server with its index and shows the result', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    m.applyManagerOption.mockResolvedValue({ ok: true, message: 'Resumed #7: run 2 is queued.' })
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Send back to the Coder for #7' }))
    expect(m.applyManagerOption).toHaveBeenCalledWith('widgets', 'k1', 1)
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Resumed #7: run 2 is queued.')
    expect(screen.queryByTestId('manager-option')).toBeNull()
  })

  it('Dismiss ignores the problem', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    m.dismissManagerProblem.mockResolvedValue({ ok: true, message: 'Dismissed' })
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Dismiss for #7' }))
    expect(m.dismissManagerProblem).toHaveBeenCalledWith('widgets', 'k1')
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Dismissed The item itself stays in the list.')
  })

  it('a refused option shows the server message and keeps the buttons', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    m.applyManagerOption.mockRejectedValue(new Error('The run is active'))
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Resume the run for #7' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The run is active')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Resume the run for #7' })).toBeEnabled())
    expect(screen.getAllByTestId('manager-option')).toHaveLength(2)
  })

  it('an answer option offers "Write my own": the review page with the draft', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({
      id: 'mq', kind: 'manager', action: 'manager_apply', issue_number: 7, title: 'Add search', problem_key: 'k2', link: '/r/widgets/runs/7/1',
      summary: 'The plan asks which database.',
      options: [
        { index: 0, label: 'Answer: Use Postgres', why: 'In the stack.', action: 'answer', recommended: true, draft: 'Use Postgres' },
        { index: 1, label: 'Answer: Use SQLite', why: 'Simpler.', action: 'answer', recommended: false, draft: 'Use SQLite' },
      ],
    })]))
    open()
    const own = await screen.findByTestId('manager-write-own')
    expect(own).toHaveTextContent('Write my own')
    expect(own).toHaveAttribute('href', '/r/widgets/runs/7/1?draft=Use%20Postgres')
  })

  it('no "Write my own" when no option answers a question', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    open()
    await screen.findByTestId('manager-options')
    expect(screen.queryByTestId('manager-write-own')).toBeNull()
  })
})

describe('InboxPage manager accessibility and copy', () => {
  it('only the clicked option shows the spinner; the others are disabled; every button names the ticket', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    m.applyManagerOption.mockReturnValue(new Promise(() => {}))
    open()
    const first = await screen.findByRole('button', { name: 'Resume the run for #7' })
    const second = screen.getByRole('button', { name: 'Send back to the Coder for #7' })
    expect(screen.getByRole('button', { name: 'Dismiss for #7' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Discuss for #7' })).toBeInTheDocument()
    await userEvent.click(second)
    expect(second.querySelector('svg.animate-spin')).not.toBeNull()
    expect(second).toHaveAttribute('aria-busy', 'true')
    expect(first.querySelector('svg.animate-spin')).toBeNull()
    expect(first).toBeDisabled()
    expect(first).not.toHaveAttribute('aria-busy')
  })

  it('a manager item without options (the digest) has an Open log link next to Dismiss', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'dg', kind: 'manager', action: 'manager_apply', issue_number: null, title: 'Daily digest', problem_key: 'k9', link: '/r/widgets/manager/log', options: [] })]))
    open()
    const link = await screen.findByTestId('manager-open-log')
    expect(link).toHaveAttribute('href', '/r/widgets/manager/log')
    expect(link).toHaveAccessibleName('Open log: Daily digest')
    expect(screen.getByRole('button', { name: 'Dismiss: Daily digest' })).toBeInTheDocument()
  })

  it('a draft longer than the cap is cut in the Write my own link', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({
      id: 'mq', kind: 'manager', action: 'manager_apply', issue_number: 7, title: 'Add search', problem_key: 'k2', link: '/r/widgets/runs/7/1',
      options: [{ index: 0, label: 'Answer: long', why: '', action: 'answer', recommended: true, draft: 'x'.repeat(5000) }],
    })]))
    open()
    const href = (await screen.findByTestId('manager-write-own')).getAttribute('href') ?? ''
    expect(href).toBe(`/r/widgets/runs/7/1?draft=${'x'.repeat(1500)}`)
  })

  it('the promotion button names the action and the text links to the manager settings', async () => {
    const item = suggestion()
    item.promotion = { action: 'resume', label: 'Resume the run', kind: 'run_failed', count: 3, text: 'Always do this automatically for run_failed?' }
    m.getAttention.mockResolvedValue(makeAttention([item]))
    open()
    expect(await screen.findByTestId('manager-promote')).toHaveTextContent('Make “Resume the run” automatic')
    expect(screen.getByTestId('manager-settings-link')).toHaveAttribute('href', '/r/widgets/settings#manager')
  })
})

describe('InboxPage manager learning and Discuss', () => {
  it('shows the promotion offer after three equal picks and its button makes the action automatic', async () => {
    const item = suggestion()
    item.promotion = { action: 'resume', label: 'Resume the run', kind: 'run_failed', count: 3, text: 'Always do this automatically for run_failed?' }
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.promoteManagerAction.mockResolvedValue({ ok: true, message: 'resume is automatic for run_failed problems from now on' })
    open()
    const row = within(await screen.findByTestId('inbox-row'))
    expect(row.getByTestId('manager-promotion')).toHaveTextContent('Always do this automatically for run_failed?')
    await userEvent.click(row.getByTestId('manager-promote'))
    expect(m.promoteManagerAction).toHaveBeenCalledWith('widgets', 'k1')
    expect(row.getAllByTestId('manager-option')).toHaveLength(2) // the buttons stay
  })

  it('has no promotion without an offer', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    open()
    await screen.findByTestId('inbox-row')
    expect(screen.queryByTestId('manager-promotion')).toBeNull()
  })

  it('Discuss opens the chat, sends the conversation and confirming a proposed action applies it', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    m.managerChat.mockResolvedValue({ reply: 'I would resume it.', actions: [{ type: 'manager_action', action: 'resume', params: { note: 'go on' }, label: 'Resume the run' }] })
    m.managerAct.mockResolvedValue({ ok: true, message: 'Resumed #7.' })
    open()
    await userEvent.click(await screen.findByTestId('manager-discuss'))
    expect(await screen.findByTestId('manager-chat')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Message'), 'what now?')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(m.managerChat).toHaveBeenCalledWith('widgets', 'k1', { messages: [{ role: 'user', content: 'what now?' }] })
    expect(await screen.findByText('I would resume it.')).toBeInTheDocument()
    expect(await screen.findByTestId('manager-chat-params')).toHaveTextContent('note: go on')
    await userEvent.click(await screen.findByTestId('manager-chat-confirm'))
    expect(m.managerAct).toHaveBeenCalledWith('widgets', 'k1', { action: 'resume', params: { note: 'go on' }, label: 'Resume the run' })
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Resumed #7.')
    expect(screen.getByTestId('manager-chat')).toBeInTheDocument()
  })

  it('shows a refused action on its card and keeps the button', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    m.managerChat.mockResolvedValue({ reply: 'Try this.', actions: [{ type: 'manager_action', action: 'resume', params: {}, label: 'Resume the run' }] })
    m.managerAct.mockRejectedValue(new Error('The action resume is turned off'))
    open()
    await userEvent.click(await screen.findByTestId('manager-discuss'))
    await userEvent.type(await screen.findByLabelText('Message'), 'go{Enter}')
    await userEvent.click(await screen.findByTestId('manager-chat-confirm'))
    expect(await screen.findByText('The action resume is turned off')).toBeInTheDocument()
    expect(screen.getByTestId('manager-chat-confirm')).toBeEnabled()
  })
})

describe('ManagerChat focus and retry', () => {
  it('focuses the message box when the chat opens', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    open()
    await userEvent.click(await screen.findByTestId('manager-discuss'))
    expect(await screen.findByLabelText('Message')).toHaveFocus()
  })

  it('a failed message has Try again, which resends it once', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    m.managerChat.mockRejectedValueOnce(new Error('The chat is down')).mockResolvedValue({ reply: 'Back again.', actions: [] })
    open()
    await userEvent.click(await screen.findByTestId('manager-discuss'))
    await userEvent.type(await screen.findByLabelText('Message'), 'hello{Enter}')
    expect(await screen.findByText('The chat is down')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('manager-chat-retry'))
    expect(await screen.findByText('Back again.')).toBeInTheDocument()
    expect(m.managerChat).toHaveBeenLastCalledWith('widgets', 'k1', { messages: [{ role: 'user', content: 'hello' }] })
    expect(screen.queryByText('The chat is down')).toBeNull()
    expect(screen.getAllByText('hello')).toHaveLength(1)
  })
})
