import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeStage } from '@/features/dashboard/fixtures'
import { api } from '@/lib/api/client'
import { buildRun } from './fixtures'
import { RunView } from './RunView'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: { getRun: vi.fn(), listRuns: vi.fn(), getRunEvents: vi.fn(), getStep: vi.fn(), getTrace: vi.fn(), getStepFile: vi.fn(), getMergeResolveTrace: vi.fn(), getMergeFixTrace: vi.fn() },
  }
})
vi.mock('@/lib/api/events', () => ({ onTrace: () => () => {} }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  window.history.replaceState(null, '', '/')
  m.listRuns.mockResolvedValue([])
  m.getRunEvents.mockResolvedValue([])
})

describe('Merge section of the run page', () => {
  it('lists every stage, failed and retried ones too, with steps, cost and the conflict trace', async () => {
    const failed = makeStage({ n: 1, status: 'failed', detail: 'Merge failed: the tests failed.', cost_usd: 0.08 })
    failed.steps[2] = { ...failed.steps[2], status: 'failed', detail: 'pytest exited with 1' }
    m.getRun.mockResolvedValue({ ...buildRun(), merge_stages: [failed, makeStage({ n: 2, resolve_dirs: [] })] })
    m.getMergeResolveTrace.mockResolvedValue({ entries: [{ seq: 1, ts: '', kind: 'text', text: 'Resolved README.md', tool: null, tool_use_id: null, input: null, is_error: null, truncated: false, blob: null, bytes: null, data: null }], next_offset: 1, done: true })
    renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={vi.fn()} />)

    const section = await screen.findByTestId('merge-section')
    const stages = within(section).getAllByTestId('merge-stage')
    expect(stages.map((s) => s.getAttribute('data-status'))).toEqual(['failed', 'succeeded'])
    expect(stages[0]).toHaveTextContent('Merge 1 · Merge failed')
    expect(stages[0]).toHaveTextContent('Merge failed: the tests failed.')
    expect(stages[0]).toHaveTextContent('$0.08')
    expect(within(stages[0]).getAllByTestId('merge-step').map((s) => s.getAttribute('data-status'))).toEqual(
      ['succeeded', 'succeeded', 'failed', 'succeeded', 'succeeded', 'succeeded'])
    expect(stages[0]).toHaveTextContent('pytest exited with 1')
    expect(within(stages[1]).queryByTestId('merge-trace')).not.toBeInTheDocument()

    await userEvent.click(within(stages[0]).getByRole('button', { name: /Conflict trace 1/ }))
    expect(await within(stages[0]).findByText(/Resolved README.md/)).toBeInTheDocument()
    expect(m.getMergeResolveTrace).toHaveBeenCalledWith('test', '42', 2, 1, 1)
  })

  it('opens the trace of a fix round after the rebase', async () => {
    m.getRun.mockResolvedValue({ ...buildRun(), merge_stages: [makeStage({ n: 1, resolve_dirs: ['merge/fix-1'] })] })
    m.getMergeFixTrace.mockResolvedValue({ entries: [{ seq: 1, ts: '', kind: 'text', text: 'Removed the duplicate guard', tool: null, tool_use_id: null, input: null, is_error: null, truncated: false, blob: null, bytes: null, data: null }], next_offset: 1, done: true })
    renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={vi.fn()} />)
    const stage = await screen.findByTestId('merge-stage')
    await userEvent.click(within(stage).getByRole('button', { name: /Fix trace 1/ }))
    expect(await within(stage).findByText(/Removed the duplicate guard/)).toBeInTheDocument()
    expect(m.getMergeFixTrace).toHaveBeenCalledWith('test', '42', 2, 1, 1)
    expect(m.getMergeResolveTrace).not.toHaveBeenCalled()
  })

  it('opens the trace of a round after a re-rebase by its full label', async () => {
    m.getRun.mockResolvedValue({ ...buildRun(), merge_stages: [makeStage({ n: 1, resolve_dirs: ['merge/fix-2-1'] })] })
    m.getMergeFixTrace.mockResolvedValue({ entries: [], next_offset: 0, done: true })
    renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={vi.fn()} />)
    const stage = await screen.findByTestId('merge-stage')
    await userEvent.click(within(stage).getByRole('button', { name: /Fix trace 1 \(rebase 2\)/ }))
    await within(stage).findByText(/The trace is empty/)
    expect(m.getMergeFixTrace).toHaveBeenCalledWith('test', '42', 2, 1, '2-1')
  })

  it('shows no Merge section when the run has no merge stage', async () => {
    m.getRun.mockResolvedValue(buildRun())
    renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={vi.fn()} />)
    await screen.findByTestId('run-view')
    expect(screen.queryByTestId('merge-section')).not.toBeInTheDocument()
  })
})
