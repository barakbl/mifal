import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import type { PlannerQuestion, StepDetail, StepReview } from '@/lib/api/types'
import { ReviewPanel } from './ReviewPanel'
import { installMemoryStorage } from './testStorage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRun: vi.fn(), getStep: vi.fn(), answerReview: vi.fn(), closeReview: vi.fn(), moveIssue: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const q = (id: string, question: string, labels: string[], recommended: string | null = null): PlannerQuestion => ({
  id, question, recommended,
  options: labels.map((label, i) => ({ id: `${id}${i}`, label, description: i === 0 ? `About ${label}` : '' })),
})

function open(items: PlannerQuestion[], entry = '/r/test') {
  const review: StepReview = {
    kind: 'questions', questions: items.map((i) => i.question), question_items: items, source_step: null, instructions: null,
    comment_id: 1, comment_at: null, answers: [], note: '', answered_at: null, answered_by: null, answer_source: null, closed: false, comment_url: null,
  }
  m.getStep.mockResolvedValue({ step: {}, output: null, trace_lines: 0, diff_files: null, verdict: null, result: null, review } as unknown as StepDetail)
  m.answerReview.mockResolvedValue({})
  renderWithProviders(<ReviewPanel open onOpenChange={vi.fn()} number={7} ticket="7" seq={2} stepId="05-ask" title="Pick" />, entry)
}

beforeEach(() => {
  vi.resetAllMocks()
  installMemoryStorage()
})

function openKind(kind: 'not_done' | 'overlap' | 'screenshots', entry = '/r/test') {
  const review = {
    kind, questions: [], question_items: [], source_step: null, instructions: null, comment_id: 1, comment_at: null, answers: [], note: '',
    answered_at: null, answered_by: null, answer_source: null, closed: false, comment_url: null, reasons: ['No test was added'], overlaps: [],
  } as unknown as StepReview
  m.getStep.mockResolvedValue({ step: {}, output: null, trace_lines: 0, diff_files: null, verdict: null, result: null, review } as unknown as StepDetail)
  renderWithProviders(<ReviewPanel open onOpenChange={vi.fn()} number={7} ticket="7" seq={2} stepId="05-ask" title="Pick" />, entry)
}

describe('choice-only reviews', () => {
  it('screenshots: accept without screenshots needs a note, retry does not (#1059)', async () => {
    m.answerReview.mockResolvedValue({})
    openKind('screenshots')
    expect(await screen.findByTestId('review-screenshots')).toBeInTheDocument()
    expect(screen.getByTestId('review-send')).toBeDisabled() // no choice yet
    await userEvent.click(screen.getByTestId('choice-accept'))
    expect(screen.getByTestId('review-send')).toBeDisabled()
    expect(screen.getByTestId('review-needs-why')).toBeInTheDocument()
    await userEvent.type(screen.getByTestId('review-note'), 'No Chromium here')
    expect(screen.getByTestId('review-send')).toBeEnabled()
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalled())
    expect(m.answerReview.mock.calls[0][2]).toMatchObject({ answers: ['accept'], note: 'No Chromium here' })
  })

  it('screenshots: retry sends without a note (#1059)', async () => {
    m.answerReview.mockResolvedValue({})
    openKind('screenshots')
    await userEvent.click(await screen.findByTestId('choice-retry'))
    expect(screen.getByTestId('review-send')).toBeEnabled()
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalled())
    expect(m.answerReview.mock.calls[0][2]).toMatchObject({ answers: ['retry'], note: '' })
  })

  it('the headline is the section heading', async () => {
    openKind('not_done')
    const h = await screen.findByTestId('review-not-done-headline')
    expect(h.tagName).toBe('H3')
  })

  it('says a choice is needed when "Write my own" seeded the note', async () => {
    openKind('overlap', '/r/test?draft=Please%20wait')
    expect(await screen.findByTestId('review-pick-choice')).toHaveTextContent('Pick a choice to send')
    expect(screen.getByTestId('review-send')).toBeDisabled()
    await userEvent.click(await screen.findByTestId('choice-wait'))
    expect(screen.queryByTestId('review-pick-choice')).not.toBeInTheDocument()
  })

  it('says where the manager draft went when there are several questions', async () => {
    open([q('a', 'One?', ['X']), q('b', 'Two?', ['Y'])], '/r/test?draft=My%20draft')
    expect(await screen.findByTestId('review-draft-note')).toHaveTextContent('first answer only')
    expect(await screen.findByTestId('answer-0')).toHaveValue('My draft')
  })
})

describe('one-tap answers', () => {
  it('shows every option as a full-width button with its description and marks the recommended one', async () => {
    open([q('a', 'Which db?', ['SQLite', 'Postgres'], 'a1')])
    const panel = await screen.findByTestId('review-panel')
    const sqlite = await within(panel).findByTestId('option-0-a0')
    expect(sqlite).toHaveTextContent('SQLite')
    expect(sqlite).toHaveTextContent('About SQLite')
    expect(sqlite).not.toHaveTextContent('Recommended')
    expect(within(panel).getByTestId('option-0-a1')).toHaveTextContent('Recommended')
    expect(within(panel).getAllByTestId('recommended-0')).toHaveLength(1)
    expect(within(panel).queryByTestId('answer-0')).not.toBeInTheDocument() // the text field waits behind "Other"
  })

  it('a tap selects the option and Send posts its label', async () => {
    open([q('a', 'Which db?', ['SQLite', 'Postgres'], 'a1')])
    await userEvent.click(await screen.findByTestId('option-0-a0'))
    expect(screen.getByTestId('option-0-a0')).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: ['SQLite'], note: '' }))
  })

  it('"Other" opens a text field and its text is the answer', async () => {
    open([q('a', 'Which db?', ['SQLite', 'Postgres'])])
    await userEvent.click(await screen.findByTestId('option-0-other'))
    await userEvent.type(screen.getByTestId('answer-0'), 'DuckDB')
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: ['DuckDB'], note: '' }))
  })

  it('a question without options is a text field from the start', async () => {
    open([{ id: 'a', question: 'Why?', options: [], recommended: null }])
    expect(await screen.findByTestId('answer-0')).toBeInTheDocument()
    expect(screen.queryByTestId('accept-all')).not.toBeInTheDocument()
  })
})

describe('Accept all recommended', () => {
  it('answers every question with its recommended option at once', async () => {
    open([q('a', 'Which db?', ['SQLite', 'Postgres'], 'Postgres'), q('b', 'Which port?', ['80', '8080'], 'b1')])
    await userEvent.click(await screen.findByTestId('accept-all-recommended'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: ['Postgres', '8080'], note: '' }))
    expect(m.answerReview).toHaveBeenCalledTimes(1)
  })

  it('fills the recommended ones and leaves the rest open when a question has no recommendation', async () => {
    open([q('a', 'Which db?', ['SQLite', 'Postgres'], 'a1'), q('b', 'Which port?', ['80', '8080'])])
    await userEvent.click(await screen.findByTestId('accept-all-recommended'))
    expect(screen.getByTestId('accept-all-hint')).toHaveTextContent('1 of 2 questions have no recommendation')
    expect(screen.getByTestId('option-0-a1')).toHaveAttribute('aria-pressed', 'true')
    expect(m.answerReview).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('option-1-b0'))
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: ['Postgres', '80'], note: '' }))
  })

  it('keeps an answer the user already typed', async () => {
    open([q('a', 'Which db?', ['SQLite', 'Postgres'], 'Postgres'), q('b', 'Which port?', ['80', '8080'], 'b1')])
    await userEvent.click(await screen.findByTestId('option-0-other'))
    await userEvent.type(screen.getByTestId('answer-0'), 'DuckDB')
    await userEvent.click(screen.getByTestId('accept-all-recommended'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: ['DuckDB', '8080'], note: '' }))
  })

  it('is not offered when nothing is recommended', async () => {
    open([q('a', 'Which db?', ['SQLite', 'Postgres'])])
    await screen.findByTestId('option-0-a0')
    expect(screen.queryByTestId('accept-all-recommended')).not.toBeInTheDocument()
  })
})
