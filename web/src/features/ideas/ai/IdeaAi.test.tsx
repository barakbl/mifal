import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { HttpError } from '@/lib/api/client/http'
import type { IdeaChatState, IdeaReview } from '@/lib/api/types'
import { makeIdea } from '../fixtures'
import { AskAnswer, AskBox } from './AskPanel'
import { ChatPanel } from './ChatPanel'
import { GrillPanel } from './GrillPanel'
import { ReviewPanel } from './ReviewPanel'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), getIdea: vi.fn(), ideaAiEstimates: vi.fn(), ideaGrillQuestions: vi.fn(), ideaGrillFinish: vi.fn(),
      ideaLastReview: vi.fn(), ideaRunReview: vi.fn(), ideaApplyReview: vi.fn(), addIdeaLink: vi.fn(),
      ideaChat: vi.fn(), sendIdeaChat: vi.fn(), decideIdeaProposal: vi.fn(), ideaBriefVersions: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const idea = makeIdea(7, { title: 'Saved carts', brief: '## Problem\nOld', brief_versions: 1 })
const on = (ui: React.ReactElement) => renderApp(ui, { path: '/r/widgets/ideas/7', route: '/r/:repo/ideas/:id' })

const QUESTION = {
  id: 'q1', text: 'Which devices?', why: 'It sets the scope.',
  options: [{ id: 'o1', label: 'Phone and laptop' }, { id: 'o2', label: 'Phone only' }],
  recommended: { option_id: 'o1', why: 'Most carts.' }, runner_up: null,
}
const REVIEW: IdeaReview = {
  value: { level: 'high', why: 'People ask.' }, effort: { level: 'medium', why: 'One screen.' }, risk: { level: 'low', why: 'Small.' },
  findings: [
    { id: 'f1', kind: 'overlap', title: 'Overlaps ticket #7', body: 'Same area.', target: { kind: 'ticket', ref: '7', label: 'ticket #7: Offline sync' } },
    { id: 'f2', kind: 'missing', title: 'No metric', body: '', target: null },
  ],
  cost_usd: 0.52, created_at: '2026-12-19T09:00:00Z', applied_version: null, applied_ids: [],
}

beforeEach(() => {
  vi.clearAllMocks()
  stubMatchMedia(false)
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.getIdea.mockResolvedValue(idea)
  m.ideaAiEstimates.mockResolvedValue({ grill_quick: 0.4, grill_normal: 1.2, grill_deep: 2.8, review: 0.5, chat: 0.1, ask: 0.15, questions: { quick: 5, normal: 10, deep: 20 } })
  m.ideaBriefVersions.mockResolvedValue({ versions: [] })
})

describe('Grill me', () => {
  it('shows the cost of each depth and of the start button, and calls nothing before the click', async () => {
    on(<GrillPanel idea={idea} onClose={() => undefined} onCompare={() => undefined} />)
    const start = await screen.findByRole('button', { name: /Start normal grill/ })
    expect(start).toHaveTextContent('~$1.20')
    expect(screen.getByTestId('depth-quick')).toHaveTextContent('~$0.40')
    expect(screen.getByTestId('depth-deep')).toHaveTextContent('~$2.80')
    await userEvent.click(screen.getByTestId('depth-deep'))
    expect(screen.getByRole('button', { name: /Start deep grill/ })).toHaveTextContent('~$2.80')
    expect(m.ideaGrillQuestions).not.toHaveBeenCalled()
    expect(m.ideaGrillFinish).not.toHaveBeenCalled()
  })

  it('asks, writes the answers into the brief and shows the new version and the cost', async () => {
    m.ideaGrillQuestions.mockResolvedValue({ questions: [QUESTION], round: 1, done: true, reason: 'frontier_empty', cost_usd: 0.12 })
    m.ideaGrillFinish.mockResolvedValue({ brief_version: 2, previous_version: 1, changes: ['Scope: phone and laptop'], summary: 'Decided.', cost_usd: 0.2 })
    const onCompare = vi.fn()
    on(<GrillPanel idea={idea} onClose={() => undefined} onCompare={onCompare} />)
    await userEvent.click(await screen.findByTestId('depth-quick'))
    await userEvent.click(screen.getByRole('button', { name: /Start quick grill/ }))
    expect(m.ideaGrillQuestions).toHaveBeenCalledWith(expect.any(String), 7, 'quick', [])
    expect(await screen.findByTestId('grill-question')).toHaveTextContent('Question 1 of 1')
    expect(screen.getByRole('button', { name: 'Answer' })).toBeDisabled()
    await userEvent.click(screen.getByLabelText(/Phone and laptop/))
    await userEvent.click(screen.getByRole('button', { name: 'Answer' }))
    const done = await screen.findByTestId('grill-done')
    expect(done).toHaveTextContent('Brief updated to v2')
    expect(done).toHaveTextContent('$0.32')
    expect(m.ideaGrillFinish).toHaveBeenCalledWith(expect.any(String), 7, expect.objectContaining({
      depth: 'quick', base_version: 1, answers: [expect.objectContaining({ answer: 'Phone and laptop', pick: 'recommended' })],
    }))
    await userEvent.click(screen.getByRole('button', { name: 'Compare v1 → v2' }))
    expect(onCompare).toHaveBeenCalledWith(1, 2)
  })

  it('a failure keeps the answers and Retry sends the same call again', async () => {
    m.ideaGrillQuestions.mockResolvedValue({ questions: [QUESTION], round: 1, done: true, cost_usd: 0.1 })
    m.ideaGrillFinish.mockRejectedValueOnce(new Error('error: the planner failed. next: try again')).mockResolvedValue({ brief_version: 2, previous_version: 1, changes: [], summary: '', cost_usd: 0.2 })
    on(<GrillPanel idea={idea} onClose={() => undefined} onCompare={() => undefined} />)
    await userEvent.click(await screen.findByRole('button', { name: /Start normal grill/ }))
    await userEvent.click(await screen.findByLabelText(/Phone only/))
    await userEvent.click(screen.getByRole('button', { name: 'Answer' }))
    const failed = await screen.findByTestId('grill-failed')
    expect(failed).toHaveTextContent('The grill stopped')
    expect(failed).toHaveTextContent('the planner failed')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('grill-done')).toHaveTextContent('Brief updated to v2')
    expect(m.ideaGrillFinish).toHaveBeenCalledTimes(2)
  })

  const answerOne = async () => {
    await userEvent.click(await screen.findByRole('button', { name: /Start normal grill/ }))
    await userEvent.click(await screen.findByLabelText(/Phone only/))
    await userEvent.click(screen.getByRole('button', { name: 'Answer' }))
  }

  it('asks before closing when an answer is not in the brief yet, and closes at once with none', async () => {
    m.ideaGrillQuestions.mockResolvedValue({ questions: [QUESTION, { ...QUESTION, id: 'q2', text: 'Which sizes?' }], round: 1, done: false, cost_usd: 0.1 })
    const onClose = vi.fn()
    on(<GrillPanel idea={idea} onClose={onClose} onCompare={() => undefined} />)
    // no answers: Escape closes at once
    await screen.findByRole('button', { name: /Start normal grill/ })
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
    onClose.mockClear()
    await userEvent.click(screen.getByRole('button', { name: /Start normal grill/ }))
    await userEvent.click(await screen.findByLabelText(/Phone only/))
    await userEvent.click(screen.getByRole('button', { name: 'Answer' }))
    await screen.findByText(/Question 2 of/)
    await userEvent.keyboard('{Escape}')
    const confirm = await screen.findByTestId('grill-close-confirm')
    expect(confirm).toHaveTextContent('1 answer')
    expect(onClose).not.toHaveBeenCalled()
    await userEvent.click(within(confirm).getByRole('button', { name: 'Keep going' }))
    expect(screen.queryByTestId('grill-close-confirm')).toBeNull()
    expect(onClose).not.toHaveBeenCalled()
    await userEvent.keyboard('{Escape}')
    await userEvent.click(await screen.findByRole('button', { name: 'Close and lose answers' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('after a 409 brief_changed there is no button that repeats the request; Start over is offered', async () => {
    m.ideaGrillQuestions.mockResolvedValue({ questions: [QUESTION], round: 1, done: true, cost_usd: 0.1 })
    m.ideaGrillFinish.mockRejectedValue(new HttpError(409, 'The brief changed', { reason: 'brief_changed' }))
    on(<GrillPanel idea={idea} onClose={() => undefined} onCompare={() => undefined} />)
    await answerOne()
    const failed = await screen.findByTestId('grill-failed')
    expect(failed).toHaveTextContent(/brief changed/i)
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Resume at question/ })).toBeNull()
    expect(screen.getByRole('button', { name: 'Start over' })).toBeInTheDocument()
  })

  it('another 409 or a 500 keeps Try again', async () => {
    m.ideaGrillQuestions.mockResolvedValue({ questions: [QUESTION], round: 1, done: true, cost_usd: 0.1 })
    m.ideaGrillFinish.mockRejectedValue(new HttpError(409, 'busy', { reason: 'other' }))
    on(<GrillPanel idea={idea} onClose={() => undefined} onCompare={() => undefined} />)
    await answerOne()
    await screen.findByTestId('grill-failed')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
})

describe('Review', () => {
  it('shows the cost on the button, runs only on the click and applies only the ticked findings', async () => {
    m.ideaLastReview.mockResolvedValue(null)
    m.ideaRunReview.mockResolvedValue(REVIEW)
    m.ideaApplyReview.mockResolvedValue({ ...REVIEW, applied_version: 2, applied_ids: ['f2'] })
    on(<ReviewPanel idea={idea} onClose={() => undefined} />)
    const run = await screen.findByRole('button', { name: /Run review/ })
    expect(run).toHaveTextContent('~$0.50')
    expect(m.ideaRunReview).not.toHaveBeenCalled()
    await userEvent.click(run)
    expect(await screen.findByTestId('review-findings')).toHaveTextContent('Overlaps ticket #7')
    expect(screen.getByTestId('score-value')).toHaveTextContent('high')
    await userEvent.click(within(screen.getByTestId('finding-f1')).getByRole('checkbox'))
    await userEvent.click(screen.getByRole('button', { name: 'Apply 1 to the brief' }))
    expect(m.ideaApplyReview).toHaveBeenCalledWith(expect.any(String), 7, ['f2'])
    expect(await screen.findByTestId('review-applied')).toHaveTextContent('Applied to the brief: v2')
    expect(screen.getByRole('button', { name: /Review again/ })).toHaveTextContent('~$0.50')
  })

  it('"Link them" is its own click and uses the link route', async () => {
    m.ideaLastReview.mockResolvedValue(REVIEW)
    m.addIdeaLink.mockResolvedValue(idea)
    on(<ReviewPanel idea={idea} onClose={() => undefined} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Link them' }))
    expect(m.addIdeaLink).toHaveBeenCalledWith(expect.any(String), 7, 'ticket', '7')
    expect(m.ideaApplyReview).not.toHaveBeenCalled()
  })

  it('a failed run shows the error and Try again with its cost', async () => {
    m.ideaLastReview.mockResolvedValue(null)
    m.ideaRunReview.mockRejectedValueOnce(new Error('error: the reviewer failed. next: try again')).mockResolvedValue(REVIEW)
    on(<ReviewPanel idea={idea} onClose={() => undefined} />)
    await userEvent.click(await screen.findByRole('button', { name: /Run review/ }))
    expect(await screen.findByTestId('review-failed')).toHaveTextContent('the reviewer failed')
    await userEvent.click(screen.getByRole('button', { name: /Try again · ~\$0.50/ }))
    expect(await screen.findByTestId('review-findings')).toBeInTheDocument()
  })
})

const proposal = (state: 'pending' | 'accepted' | 'rejected') => ({
  id: 2, section: 'Problem', before: 'Old', after: 'Sharper', state, version: state === 'accepted' ? 2 : null,
})
const chatWith = (state: 'pending' | 'accepted' | 'rejected'): IdeaChatState => ({
  total_cost_usd: 0.08, examples: ['What could go wrong?'],
  messages: [
    { id: 1, role: 'user', text: 'Rewrite the problem', cost_usd: 0, proposal: null, created_at: '2026-12-19T09:00:00Z' },
    { id: 2, role: 'assistant', text: 'I propose this.', cost_usd: 0.08, proposal: proposal(state), created_at: '2026-12-19T09:00:01Z' },
  ],
})

describe('Chat', () => {
  it('is empty with example prompts, which fill the box and send nothing', async () => {
    m.ideaChat.mockResolvedValue({ messages: [], total_cost_usd: 0, examples: ['What could go wrong?'] })
    on(<ChatPanel idea={idea} onClose={() => undefined} />)
    await userEvent.click(await screen.findByRole('button', { name: 'What could go wrong?' }))
    expect(screen.getByLabelText('Message')).toHaveValue('What could go wrong?')
    expect(m.sendIdeaChat).not.toHaveBeenCalled()
  })

  it('shows a proposed edit as a diff; Accept saves it and the card says so', async () => {
    m.ideaChat.mockResolvedValue(chatWith('pending'))
    m.decideIdeaProposal.mockResolvedValue(chatWith('accepted'))
    on(<ChatPanel idea={idea} onClose={() => undefined} />)
    const card = await screen.findByTestId('proposal')
    expect(card).toHaveTextContent('- Old')
    expect(card).toHaveTextContent('+ Sharper')
    expect(screen.getByText('$0.08', { selector: 'p' })).toBeInTheDocument()
    expect(m.decideIdeaProposal).not.toHaveBeenCalled()
    await userEvent.click(within(card).getByRole('button', { name: 'Accept as v2' }))
    expect(m.decideIdeaProposal).toHaveBeenCalledWith(expect.any(String), 7, 2, 'accept')
    await waitFor(() => expect(screen.getByTestId('proposal')).toHaveTextContent('Edit accepted · brief is now v2'))
  })

  it('Reject leaves the brief as it is', async () => {
    m.ideaChat.mockResolvedValue(chatWith('pending'))
    m.decideIdeaProposal.mockResolvedValue(chatWith('rejected'))
    on(<ChatPanel idea={idea} onClose={() => undefined} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Reject' }))
    expect(m.decideIdeaProposal).toHaveBeenCalledWith(expect.any(String), 7, 2, 'reject')
    await waitFor(() => expect(screen.getByTestId('proposal')).toHaveTextContent('Edit rejected · the brief is unchanged'))
  })

  it('a failed answer keeps the message and Retry sends it again', async () => {
    m.ideaChat.mockResolvedValue({ messages: [], total_cost_usd: 0, examples: [] })
    m.sendIdeaChat.mockRejectedValueOnce(new Error('error: no answer. next: try again')).mockResolvedValue(chatWith('rejected'))
    on(<ChatPanel idea={idea} onClose={() => undefined} />)
    await userEvent.type(await screen.findByLabelText('Message'), 'hello{Control>}{Enter}{/Control}')
    expect(await screen.findByTestId('chat-failed')).toHaveTextContent('no answer')
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(m.sendIdeaChat).toHaveBeenCalledTimes(2)
    expect(m.sendIdeaChat).toHaveBeenLastCalledWith(expect.any(String), 7, 'hello')
  })
})

describe('Ask', () => {
  it('shows its cost on the button and sends only on submit', async () => {
    m.ideaAiEstimates.mockResolvedValue({ grill_quick: 0.4, grill_normal: 1.2, grill_deep: 2.8, review: 0.5, chat: 0.1, ask: 0.15, questions: {} })
    const onAsk = vi.fn()
    on(<AskBox busy={false} onAsk={onAsk} />)
    const button = screen.getByRole('button', { name: /^Ask/ })
    expect(button).toHaveTextContent('~$0.15')
    expect(button).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Ask a question about your ideas'), 'Which are about carts?')
    expect(onAsk).not.toHaveBeenCalled()
    await userEvent.click(button)
    expect(onAsk).toHaveBeenCalledWith('Which are about carts?')
  })

  it('answers with links to the ideas and the cost; a failure has Retry', async () => {
    const onRetry = vi.fn()
    const { rerender } = on(<AskAnswer question="q" pending={false} error={null} data={{ answer: '2 ideas **match**.', ideas: [{ id: 3, title: 'Saved carts' }], cost_usd: 0.14 }} onRetry={onRetry} onDismiss={() => undefined} />)
    expect(screen.getByRole('link', { name: 'Saved carts' })).toHaveAttribute('href', expect.stringMatching(/\/ideas\/3$/))
    expect(screen.getByTestId('ask-answer')).toHaveTextContent('This answer cost $0.14')
    rerender(<AskAnswer question="q" pending={false} error={new Error('error: failed. next: try again')} data={undefined} onRetry={onRetry} onDismiss={() => undefined} />)
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRetry).toHaveBeenCalled()
  })
})
