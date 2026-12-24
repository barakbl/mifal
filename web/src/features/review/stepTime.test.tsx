import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import type { StepDetail, StepReview } from '@/lib/api/types'
import { ReviewPanel } from './ReviewPanel'
import { StepTimePanel } from './StepTimePanel'
import { durationText, stepTimeLabel } from './stepTime'
import { installMemoryStorage } from './testStorage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRun: vi.fn(), getStep: vi.fn(), answerReview: vi.fn(), answerStepTime: vi.fn(), closeReview: vi.fn(), moveIssue: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  installMemoryStorage()
})

describe('the limit label', () => {
  it('says the limit and its extensions', () => {
    expect(stepTimeLabel({ base_s: 7200, extra_s: 3600, extensions: 1, max_extensions: 2 })).toBe('2 h + 1 h, extension 1 of 2')
    expect(stepTimeLabel({ base_s: 7200, extra_s: 7200, extensions: 2, max_extensions: 2 })).toBe('2 h + 2 h, extension 2 of 2')
    expect(stepTimeLabel({ base_s: 1200, extra_s: 0, extensions: 0, max_extensions: 2 })).toBe('20 min')
  })

  it('writes durations the way people say them', () => {
    expect(durationText(5400)).toBe('1 h 30 min')
    expect(durationText(20)).toBe('1 min')
  })
})

describe('the panel', () => {
  it('has the three answers and sends each one', async () => {
    m.answerStepTime.mockResolvedValue({})
    renderWithProviders(<StepTimePanel number={7} ticket="7" seq={1} />)
    expect(screen.getByTestId('step-time-60')).toHaveTextContent('1 more hour')
    expect(screen.getByTestId('step-time-120')).toHaveTextContent('2 more hours')
    expect(screen.getByTestId('step-time-stop')).toHaveTextContent('Stop here')
    await userEvent.click(screen.getByTestId('step-time-120'))
    await waitFor(() => expect(m.answerStepTime).toHaveBeenCalledWith('test', 7, { choice: 'extend', minutes: 120, step_id: null }))
    await userEvent.click(screen.getByTestId('step-time-stop'))
    await waitFor(() => expect(m.answerStepTime).toHaveBeenLastCalledWith('test', 7, { choice: 'stop', step_id: null }))
  })

  it('keeps 44 px targets that stack on a phone', () => {
    renderWithProviders(<StepTimePanel number={7} ticket="7" seq={1} />)
    const panel = screen.getByTestId('step-time-panel')
    expect(panel.className).toContain('flex-col')
    for (const id of ['step-time-60', 'step-time-120', 'step-time-stop']) expect(screen.getByTestId(id).className).toContain('min-h-11')
  })
})

describe('the review of a run that waits for time', () => {
  it('shows the facts and the three buttons, not a text box', async () => {
    const review: StepReview = {
      kind: 'more_time', questions: [], source_step: '04-coder', instructions: null, comment_id: null, comment_at: null, answers: [], note: '',
      answered_at: null, answered_by: null, answer_source: null, closed: false, comment_url: null,
    }
    m.getStep.mockResolvedValue({ step: {}, output: '## Coder needs more time\n\n- Cost: $1.50\n- Files changed: 14', trace_lines: 0, diff_files: null, verdict: null, result: null, review } as unknown as StepDetail)
    renderWithProviders(<ReviewPanel open onOpenChange={vi.fn()} number={7} ticket="7" seq={1} stepId="06-more-time" title="More time" />)
    expect(await screen.findByTestId('step-time-panel')).toBeInTheDocument()
    expect(screen.getByTestId('review-output')).toHaveTextContent('Files changed: 14')
    expect(screen.queryByTestId('review-note')).toBeNull()
  })
})
