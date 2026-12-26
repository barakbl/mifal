import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import type { PlannerQuestion, StepDetail, StepReview } from '@/lib/api/types'
import { ReviewPanel } from './ReviewPanel'
import { installMemoryStorage } from './testStorage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRun: vi.fn(), getStep: vi.fn(), answerReview: vi.fn(), closeReview: vi.fn(), moveIssue: vi.fn(), postPicks: vi.fn(), getPicks: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

/** #1473: the question as the server serves it before the first pick: in the stored order, no pick, no reason */
const hidden: PlannerQuestion = {
  id: 'q1', question: 'Which transport?', recommended: null,
  options: [{ id: 'ws', label: 'WebSocket', description: 'Two-way.' }, { id: 'sse', label: 'SSE', description: 'One-way.' }],
}

function open(state: 'first' | 'compare' = 'first', item: PlannerQuestion = hidden, notSure = false, items: PlannerQuestion[] = [item], firsts: Record<string, unknown> = {}) {
  const review = {
    kind: 'questions', questions: items.map((x) => x.question), question_items: items, source_step: null, instructions: null, comment_id: 1, comment_at: null,
    answers: [], note: '', answered_at: null, answered_by: null, answer_source: null, closed: false, comment_url: null,
    picks: { round: 1, state, assistant_state: 'open', measured: true, questions: items.map((x) => ({ id: x.id, order: ['ws', 'sse'], not_sure: notSure, reason: null, first: firsts[x.id] ?? null })) },
  } as unknown as StepReview
  m.getStep.mockResolvedValue({ step: {}, output: null, trace_lines: 0, diff_files: null, verdict: null, result: null, review } as unknown as StepDetail)
  m.postPicks.mockResolvedValue({ state: 'compare' })
  m.getPicks.mockResolvedValue({ round: 1, state: 'compare', assistant_state: 'open', measured: true, questions: [] })
  renderWithProviders(<ReviewPanel open onOpenChange={vi.fn()} number={7} ticket="7" seq={2} stepId="05-ask" title="Pick" />)
}

beforeEach(() => { vi.resetAllMocks(); installMemoryStorage() })

describe('answer first (#1473)', () => {
  it('says so in words, shows the options in the served order, and has no mark or Accept all', async () => {
    open()
    expect(await screen.findByTestId('answer-first-note')).toHaveTextContent('Your pick first. mifal’s pick comes after.')
    const options = screen.getAllByTestId(/^option-0-(ws|sse)$/)
    expect(options.map((o) => o.getAttribute('data-testid'))).toEqual(['option-0-ws', 'option-0-sse'])
    expect(screen.queryByText('Recommended')).toBeNull()
    expect(screen.queryByTestId('accept-all-recommended')).toBeNull()
    expect(document.querySelector('[data-recommended]')).toBeNull()
  })

  it('sends the first pick as an option id to the picks route, not as the answer', async () => {
    open()
    await userEvent.click(await screen.findByTestId('option-0-sse'))
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.postPicks).toHaveBeenCalled())
    expect(m.postPicks.mock.calls[0].slice(2)).toEqual(['first', { round: 1, picks: [{ question: 'q1', option: 'sse' }], note: '' }])
    expect(m.answerReview).not.toHaveBeenCalled()
  })

  it('"I\'m not sure, show me" stores not sure; the reason is one optional tap', async () => {
    open()
    await userEvent.click(await screen.findByTestId('not-sure-0'))
    await waitFor(() => expect(m.postPicks).toHaveBeenCalled())
    expect(m.postPicks.mock.calls[0].slice(2)).toEqual(['reveal', { round: 1, question: 'q1', reason: null }])
  })

  it('after the pick is shown the reason can be tapped or skipped (Send is not held up)', async () => {
    open('first', { ...hidden, recommended: 'ws' }, true)
    await userEvent.click(await screen.findByTestId('reason-0-cant_choose'))
    await waitFor(() => expect(m.postPicks).toHaveBeenCalled())
    expect(m.postPicks.mock.calls[0][3]).toEqual({ round: 1, question: 'q1', reason: 'cant_choose' })
    await userEvent.click(screen.getByTestId('option-0-ws'))
    expect(screen.getByTestId('review-send')).toBeEnabled()
  })

  it('a round at the second screen (page closed in between) opens the picks, not the form', async () => {
    open('compare')
    expect(await screen.findByTestId('picks-screen')).toBeInTheDocument()
    expect(screen.queryByTestId('answer-first-note')).toBeNull()
  })

  it('restores the first picks already stored: shown as made, locked, and not sent again', async () => {
    const two: PlannerQuestion = { ...hidden, id: 'q2', question: 'Which store?' }
    open('first', hidden, false, [hidden, two], { q1: { question: 'q1', option: 'sse' } })
    expect(await screen.findByTestId('option-0-sse')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('option-0-sse')).toBeDisabled()
    await userEvent.click(screen.getByTestId('option-1-ws'))
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.postPicks).toHaveBeenCalled())
    expect(m.postPicks.mock.calls[0][3]).toEqual({ round: 1, picks: [{ question: 'q2', option: 'ws' }], note: '' })
  })

  it('a question of the ticket may stay empty: it is sent as skipped', async () => {
    const t: PlannerQuestion = { ...hidden, id: 'tq1', question: 'Ticket question?', options: [] }
    open('first', t)
    await userEvent.click(await screen.findByTestId('review-send'))
    await waitFor(() => expect(m.postPicks).toHaveBeenCalled())
    expect(m.postPicks.mock.calls[0][3].picks).toEqual([{ question: 'tq1', text: '' }])
  })
})
