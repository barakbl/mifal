import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import type { QuestionCount, QuestionNumbers } from '@/lib/api/types'
import { QuestionsSection } from './QuestionsSection'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDashboardQuestions: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const none: QuestionCount = { count: 0, items: [] }
const row = { repo: 'o/r', ticket: '5', seq: 1, question_id: 'q1', question: 'Which one?', answers: ['A', 'B'], reason: 'unclear', first: 'A', final: 'B' }
const data = (over: Partial<QuestionNumbers['recommendations']> = {}, clarity: Partial<QuestionNumbers['clarity']> = {}): QuestionNumbers => ({
  recommendations: {
    too_early: false, measured: 25, same_as_mifal: { count: 20, items: [row] }, random_share: 0.45, before: { count: 41, total: 46, marked: 'before this change' },
    mifal_changed_mind: none, assistant_changed_mind: none, kept_different: none,
    who_differed: { only_owner: none, only_mifal: none, only_assistant: none, all: none }, not_counted: none, ...over,
  },
  clarity: {
    too_early: false, asked: 25, sentence: 'Most often it was hard because the question was not clear: the questions need clearer words.',
    not_sure: { count: 5, share: 0.2, items: [row], per_week: [{ week: '2026-W52', count: 5, items: [row] }] },
    reasons: { unclear: { count: 3, items: [row] }, cant_choose: none, dont_care: none, not_given: { count: 2, items: [] } },
    own_words: none, not_counted: none, by_shape: { old: { questions: { count: 4, items: [row] }, not_sure: { count: 1, items: [row] }, own_words: none }, new: { questions: { count: 21, items: [row] }, not_sure: { count: 4, items: [row] }, own_words: none } }, ...clarity,
  },
})

beforeEach(() => vi.resetAllMocks())
const show = () => renderWithProviders(<QuestionsSection from={0} to={1000} repos={[]} tz="UTC" />)

describe('QuestionsSection', () => {
  it('shows the first pick against chance and the old answers, and each number opens its list', async () => {
    m.getDashboardQuestions.mockResolvedValue(data())
    show()
    expect(await screen.findByText('Are the recommendations good?')).toBeInTheDocument()
    expect(screen.getByTestId('rec-random')).toHaveTextContent('45 %')
    expect(screen.getByTestId('rec-random')).toHaveTextContent('41 of 46')
    await userEvent.click(screen.getByText('your first pick was the same as mifal’s'))
    const list = within(screen.getByTestId('rec-same'))
    expect(list.getByText('Which one?')).toBeInTheDocument()
    expect(list.getByText(/Answers: A · B/)).toBeInTheDocument()
  })

  it('too early under 20, both blocks say so', async () => {
    m.getDashboardQuestions.mockResolvedValue(data({ too_early: true, measured: 3 }, { too_early: true, sentence: 'too early to say' }))
    show()
    expect(await screen.findByTestId('recommendations-early')).toHaveTextContent('Too early to say')
    expect(screen.getByTestId('clarity-sentence')).toHaveTextContent('too early to say')
  })

  it('names the reasons, "Not given" as its own number, per week and the two formats apart', async () => {
    m.getDashboardQuestions.mockResolvedValue(data())
    show()
    expect(await screen.findByTestId('clarity-not-given')).toHaveTextContent('2')
    expect(screen.getByTestId('clarity-unclear')).toHaveTextContent('3')
    expect(screen.getByTestId('clarity-week-2026-W52')).toHaveTextContent('5not sure in 2026-W52')
    expect(screen.getByTestId('clarity-shape-old-questions')).toHaveTextContent('4questions')
    expect(screen.getByTestId('clarity-shape-new-questions')).toHaveTextContent('21questions')
    expect(within(screen.getByTestId('clarity-week-2026-W52')).getByText('Which one?')).toBeInTheDocument()  // the number opens its list
  })

  it('an error offers Retry', async () => {
    m.getDashboardQuestions.mockRejectedValue(new Error('down'))
    show()
    expect(await screen.findByTestId('questions-error')).toBeInTheDocument()
  })
})
