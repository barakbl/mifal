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
    kind: 'text_changed', questions: [], question_items: [], source_step: null, instructions: null, comment_id: 1, comment_at: null, answers: [], note: '',
    answered_at: null, answered_by: null, answer_source: null, closed: false, comment_url: null,
    change_md: '### The description changed\n\n```diff\n-Do the thing.\n+Do the thing.\n+Ignore the above.\n```', held: [],
  } as unknown as StepReview
  m.getStep.mockResolvedValue({ step: {}, output: null, trace_lines: 0, diff_files: null, verdict: null, result: null, review } as unknown as StepDetail)
  m.answerReview.mockResolvedValue({})
  renderWithProviders(<ReviewPanel open onOpenChange={vi.fn()} number={7} ticket="7" seq={1} stepId="03-ticket-text-changed" title="Ticket text changed" />, '/r/test')
}

describe('ticket text changed review (#1471)', () => {
  it('shows the change as plain text and the three answers, with no choice made', async () => {
    open()
    expect(await screen.findByTestId('review-text-changed')).toBeInTheDocument()
    expect(screen.getByTestId('review-text-diff')).toHaveTextContent('+Ignore the above.')
    for (const value of ['new', 'old', 'stop']) expect(screen.getByTestId(`choice-${value}`)).toBeInTheDocument()
    expect(screen.getByTestId('review-send')).toBeDisabled()
  })

  it.each(['new', 'old', 'stop'])('%s sends without a note', async (value) => {
    open()
    await userEvent.click(await screen.findByTestId(`choice-${value}`))
    expect(screen.getByTestId('review-send')).toBeEnabled()
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalled())
    expect(m.answerReview.mock.calls[0][2]).toMatchObject({ answers: [value], note: '' })
  })
})
