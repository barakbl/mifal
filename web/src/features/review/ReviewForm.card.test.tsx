import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeAttention, makeItem } from '@/features/inbox/fixtures'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import type { StepDetail, StepReview } from '@/lib/api/types'
import { ReviewPanel } from './ReviewPanel'
import { installMemoryStorage } from './testStorage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRun: vi.fn(), getStep: vi.fn(), answerReview: vi.fn(), closeReview: vi.fn(), moveIssue: vi.fn(), getAttention: vi.fn(), getCoderModelPreset: vi.fn(), getModelEstimate: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const est = { from_usd: 0.7, to_usd: 3.1, basis: 'history', from_samples: 30, to_samples: 30, cheaper: false }
const manager = () => makeItem({
  id: 'mg', kind: 'manager', action: 'manager_apply', repo: 'test', issue_number: 7, problem_key: 'k1', summary: 'Half of it was fixed.', cause: 'skill',
  options: [
    { index: 0, label: 'Merge anyway', why: 'Ship it.', action: 'merge', recommended: false },
    { index: 1, label: 'Send back to the Coder', why: 'Again.', action: 'send_back', recommended: true, note: 'Handle the empty list' },
  ],
})

function open(items: ReturnType<typeof manager>[]) {
  const review = {
    kind: 'not_done', questions: [], question_items: [], source_step: null, instructions: null, comment_id: 1, comment_at: null, answers: [], note: '',
    answered_at: null, answered_by: null, answer_source: null, closed: false, comment_url: null, reasons: ['No test was added'], overlaps: [],
  } as unknown as StepReview
  m.getStep.mockResolvedValue({ step: {}, output: null, trace_lines: 0, diff_files: null, verdict: null, result: null, review } as unknown as StepDetail)
  m.getAttention.mockResolvedValue(makeAttention(items))
  m.getCoderModelPreset.mockResolvedValue({ preset: { model: 'opus', effort: 'high' }, why: 'Twice on Sonnet', current: { model: 'sonnet', effort: 'medium' }, estimate: est })
  m.answerReview.mockResolvedValue({})
  renderWithProviders(<ReviewPanel open onOpenChange={vi.fn()} number={7} ticket="7" seq={2} stepId="05-ask" title="Not done" />)
}

beforeEach(() => {
  vi.resetAllMocks()
  installMemoryStorage()
})

describe('the review card on the run page', () => {
  it('shows the card of the ticket\'s manager item above the choices and sends back with the model', async () => {
    open([manager()])
    expect(await screen.findByTestId('run-review-card')).toHaveTextContent('Half of it was fixed.')
    expect(screen.getByTestId('review-not-done')).toBeInTheDocument()
    await userEvent.click(await screen.findByRole('button', { name: 'Send back to the Coder for #7', expanded: false }))
    await userEvent.click(await screen.findByTestId('review-card-send-button'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: ['coder'], note: 'Handle the empty list', model: 'opus', effort: 'high' }))
  })

  it('shows the plain form when the manager has no decision for the ticket', async () => {
    open([])
    expect(await screen.findByTestId('review-not-done')).toBeInTheDocument()
    await waitFor(() => expect(m.getAttention).toHaveBeenCalled())
    expect(screen.queryByTestId('run-review-card')).toBeNull()
  })
})
