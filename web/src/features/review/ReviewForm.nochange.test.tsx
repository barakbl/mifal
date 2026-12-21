import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import type { StepDetail, StepReview } from '@/lib/api/types'
import { ReviewPanel } from './ReviewPanel'
import { installMemoryStorage } from './testStorage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRun: vi.fn(), getStep: vi.fn(), answerReview: vi.fn(), closeReview: vi.fn(), moveIssue: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  installMemoryStorage()
})

function open() {
  const review = {
    kind: 'no_change', questions: [], question_items: [], source_step: '20-coder', instructions: null, comment_id: 1, comment_at: null, answers: [], note: '',
    answered_at: null, answered_by: null, answer_source: null, closed: false, comment_url: null,
    reasons: ['Undo is disabled (ChallengeCard.tsx:37)', 'No test for the retry path'], coder_says: 'The code already handles this; I changed nothing.',
  } as unknown as StepReview
  m.getStep.mockResolvedValue({ step: {}, output: null, trace_lines: 0, diff_files: null, verdict: null, result: null, review } as unknown as StepDetail)
  m.answerReview.mockResolvedValue({})
  renderWithProviders(<ReviewPanel open onOpenChange={vi.fn()} number={7} ticket="7" seq={2} stepId="21-nothing-changed" title="Nothing changed?" />, '/r/test')
}

describe('nothing changed? review (#1243)', () => {
  it('shows the findings, the Coder\'s own reason and the four answers', async () => {
    open()
    expect(await screen.findByTestId('review-no-change')).toBeInTheDocument()
    const items = screen.getByTestId('review-reasons').querySelectorAll('li')
    expect(Array.from(items).map((li) => li.textContent)).toEqual(['Undo is disabled (ChallengeCard.tsx:37)', 'No test for the retry path'])
    expect(screen.getByTestId('review-coder-says')).toHaveTextContent('I changed nothing')
    for (const value of ['accept', 'again', 'ticket_changed', 'stop']) expect(screen.getByTestId(`choice-${value}`)).toBeInTheDocument()
    expect(screen.getByTestId('review-send')).toBeDisabled() // no choice yet
  })

  it('accept needs a reason, the other answers do not', async () => {
    open()
    await userEvent.click(await screen.findByTestId('choice-accept'))
    expect(screen.getByTestId('review-send')).toBeDisabled()
    expect(screen.getByTestId('review-needs-why')).toHaveTextContent('Say why you accept the findings')
    await userEvent.type(screen.getByTestId('review-note'), 'The guard is in the caller')
    expect(screen.getByTestId('review-send')).toBeEnabled()
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalled())
    expect(m.answerReview.mock.calls[0][2]).toMatchObject({ answers: ['accept'], note: 'The guard is in the caller' })
  })

  it.each(['again', 'ticket_changed', 'stop'])('%s sends without a note', async (value) => {
    open()
    await userEvent.click(await screen.findByTestId(`choice-${value}`))
    expect(screen.getByTestId('review-send')).toBeEnabled()
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalled())
    expect(m.answerReview.mock.calls[0][2]).toMatchObject({ answers: [value], note: '' })
  })
})
