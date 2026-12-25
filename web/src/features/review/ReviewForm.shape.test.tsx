import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { PlannerView } from '@/features/runs/StepSections'
import { api } from '@/lib/api/client'
import type { PlannerOutput, PlannerQuestion, StepDetail, StepReview } from '@/lib/api/types'
import { oldQuestion, shapedQuestion } from './questionFixtures'
import { ReviewAnswers } from './ReviewForm'
import { ReviewPanel } from './ReviewPanel'
import { changeLine, isShaped, pickLine } from './QuestionText'
import { installMemoryStorage } from './testStorage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRun: vi.fn(), getStep: vi.fn(), answerReview: vi.fn(), closeReview: vi.fn(), moveIssue: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const reviewOf = (items: PlannerQuestion[], over: Partial<StepReview> = {}): StepReview => ({
  kind: 'questions', questions: items.map((i) => i.question), question_items: items, source_step: null, instructions: null,
  comment_id: 1, comment_at: null, answers: [], note: '', answered_at: null, answered_by: null, answer_source: null, closed: false, comment_url: null, ...over,
})

function open(items: PlannerQuestion[]) {
  m.getStep.mockResolvedValue({ step: {}, output: null, trace_lines: 0, diff_files: null, verdict: null, result: null, review: reviewOf(items) } as unknown as StepDetail)
  m.answerReview.mockResolvedValue({})
  renderWithProviders(<ReviewPanel open onOpenChange={vi.fn()} number={7} ticket="7" seq={2} stepId="05-ask" title="Pick" />, '/r/test')
}

beforeEach(() => {
  vi.resetAllMocks()
  installMemoryStorage()
})

describe('the text of a question', () => {
  it('knows a shaped question from an old one', () => {
    expect(isShaped(shapedQuestion())).toBe(true)
    expect(isShaped(oldQuestion())).toBe(false)
  })

  it('says easy or hard to change, and the pick with its reason', () => {
    expect(changeLine(shapedQuestion())).toBe('Easy to change later: it only affects new tests.')
    expect(changeLine(shapedQuestion({ reversible: false, change_note: 'the file format changes' }))).toBe('Hard to change later, because the file format changes.')
    expect(changeLine(shapedQuestion({ reversible: null }))).toBe('')
    expect(pickLine(shapedQuestion())).toBe('mifal would pick: Count it as a result, because running out of turns is what this test should find.')
    expect(pickLine(shapedQuestion({ recommended: null }))).toBe('')
  })
})

describe('the answer form of a full question', () => {
  it('shows the parts in order, every answer with You get and The catch, and no Recommended badge', async () => {
    open([shapedQuestion()])
    const first = await screen.findByTestId('question-0-where')
    expect(first).toHaveTextContent('Where we are:')
    const parts = ['question-0-where', 'question-0-what', 'question-0-why', 'question-0-question', 'option-0-count', 'option-0-stop', 'change-0', 'pick-0']
    const nodes = parts.map((id) => screen.getByTestId(id))
    nodes.slice(1).forEach((n, i) => expect(nodes[i].compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy())
    expect(screen.getByTestId('question-0-question')).toHaveTextContent('What should count when a side runs out of turns?')
    const option = screen.getByTestId('option-0-count')
    expect(option).toHaveTextContent('Count it as a result')
    expect(option).toHaveTextContent('You get: an honest test')
    expect(option).toHaveTextContent('The catch: one unlucky run counts against that side.')
    expect(screen.queryByTestId('recommended-0')).toBeNull()
    expect(screen.getByTestId('pick-0')).toHaveTextContent('mifal would pick: Count it as a result, because')
    expect(screen.getByTestId('change-0')).toHaveTextContent('Easy to change later')
    // the pick is after "Other", which is after the last answer
    const other = screen.getByTestId('option-0-other')
    expect(other.compareDocumentPosition(screen.getByTestId('pick-0')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('the whole row is one button: a click on its text selects the answer', async () => {
    open([shapedQuestion()])
    const row = await screen.findByTestId('option-0-retry')
    expect(row.tagName).toBe('BUTTON')
    await userEvent.click(within(row).getByText(/it costs more and takes longer/))
    expect(row).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalled())
    expect(m.answerReview.mock.calls[0][2]).toMatchObject({ answers: ['Try once more, then count it'] })
  })

  it('the group is named by the question only', async () => {
    open([shapedQuestion()])
    const row = await screen.findByTestId('option-0-count')
    const group = row.closest('[role="group"]')!
    const label = document.getElementById(group.getAttribute('aria-labelledby')!)!
    expect(label).toHaveTextContent('What should count when a side runs out of turns?')
    expect(label).not.toHaveTextContent('Where we are')
  })

  it('Accept all recommended comes after the questions, an old question keeps it on top', async () => {
    open([shapedQuestion()])
    const accept = await screen.findByTestId('accept-all-recommended')
    expect(screen.getByTestId('pick-0').compareDocumentPosition(accept) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('an old question still shows its description, the badge and Accept all above the questions', async () => {
    open([oldQuestion()])
    const accept = await screen.findByTestId('accept-all-recommended')
    expect(screen.getByTestId('option-0-sse')).toHaveTextContent('One-way, simple.')
    expect(screen.getByTestId('recommended-0')).toBeInTheDocument()
    expect(accept.compareDocumentPosition(screen.getByTestId('option-0-sse')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.queryByTestId('pick-0')).toBeNull()
    expect(screen.queryByTestId('question-0-where')).toBeNull()
  })

  it('the links of the footer also sit at the end of the scroll area for a full question', async () => {
    open([shapedQuestion()])
    await screen.findByTestId('option-0-count')
    expect(screen.getByTestId('review-backlog-hint-end')).toBeInTheDocument()
    expect(screen.getByTestId('review-backlog-hint')).toHaveClass('max-sm:hidden')
  })
})

describe('the view of a finished or waiting question', () => {
  it('a finished review shows the question and the answer, and the whole question behind a button', () => {
    const review = reviewOf([shapedQuestion(), oldQuestion()], { answers: ['Count it as a result', 'SSE'], answered_at: '2026-12-25T09:00:00Z' })
    renderWithProviders(<ReviewAnswers review={review} />)
    const whole = screen.getByTestId('review-whole-question-0')
    expect(whole).toHaveTextContent('Show the whole question')
    expect(whole).toHaveTextContent('The catch: one unlucky run counts against that side.')
    expect(screen.queryByTestId('review-whole-question-1')).toBeNull()
    expect(screen.getByText('SSE')).toBeInTheDocument()
  })

  it('the Planner view shows a full question in order and an old one as before', () => {
    const planner = {
      plan_md: 'plan', risk: { level: 'low', note: '' }, next: 'ask', research_questions: [],
      questions: [shapedQuestion(), oldQuestion()],
    } as unknown as PlannerOutput
    renderWithProviders(<PlannerView planner={planner} />)
    const full = screen.getByTestId('planner-question-0')
    expect(full).toHaveTextContent('Where we are:')
    expect(full).toHaveTextContent('You get: less bad luck in the result.')
    expect(full.textContent!.indexOf('Why it matters')).toBeLessThan(full.textContent!.indexOf('What should count'))
    expect(full.textContent!.indexOf('The catch: you learn nothing')).toBeLessThan(full.textContent!.indexOf('mifal would pick'))
    expect(screen.getByTestId('planner-options-1')).toHaveTextContent('One-way, simple.')
    expect(screen.getAllByTestId('planner-recommended')).toHaveLength(1)
  })
})
