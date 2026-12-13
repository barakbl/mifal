import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { Board, BoardCard, MergeStageRecord, StorySentence } from '@/lib/api/types'
import { buildRun, events } from './fixtures'
import { RunView } from './RunView'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getRun: vi.fn(), listRuns: vi.fn(), getRunEvents: vi.fn(), getStep: vi.fn(), getTrace: vi.fn(), getStepFile: vi.fn(),
      getWorkflowBoard: vi.fn(), listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(), runMerge: vi.fn(),
    },
  }
})
vi.mock('@/lib/api/events', () => ({ onTrace: () => () => {} }))

const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const pr = { number: 201, url: 'https://github.com/acme/app/pull/201' }

const stage = (over: Partial<MergeStageRecord> = {}): MergeStageRecord => ({
  n: 1, status: 'failed', pr: 201, head: 'abcdef1', category: null, detail: 'boom', summary: 'CI failed on lint', cost_usd: 0,
  tokens: { input: 0, output: 0, cache_read: 0, cache_write: 0 }, started_at: null, finished_at: null, run_seq: 2, steps: [], resolve_dirs: [], ...over,
})

const board = (card: Partial<BoardCard> | null, over: Partial<Board> = {}) => ({
  merge_enabled: true, prod_verify: false, cards: card ? [{ number: 42, run: { seq: 2, status: 'succeeded' }, ...card }] : [], ...over,
}) as unknown as Board

function setup(opts: { board?: Board; stages?: MergeStageRecord[]; pr?: typeof pr | null; story?: StorySentence[] } = {}) {
  const detail = buildRun({ status: 'succeeded', pr: opts.pr === undefined ? pr : opts.pr } as never)
  detail.merge_stages = opts.stages ?? []
  detail.story = opts.story
  m.getRun.mockResolvedValue(detail)
  m.listRuns.mockResolvedValue([])
  m.getRunEvents.mockResolvedValue(events)
  m.getStep.mockResolvedValue({ step: detail.record.steps[0], output: null, verdict: null, result: null, diff_files: null, trace_lines: 0 })
  m.getTrace.mockResolvedValue({ entries: [], next_offset: 0, done: true })
  m.getStepFile.mockResolvedValue('')
  m.getWorkflowBoard.mockResolvedValue(opts.board ?? board(null))
  m.listWorkflows.mockResolvedValue([])
  m.listWorkflowTypes.mockResolvedValue([])
  renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={() => {}} />)
  return detail
}

beforeEach(() => {
  vi.resetAllMocks()
  window.history.replaceState(null, '', '/')
})

describe('merge in the header', () => {
  it.each([
    ['merging', { merge_state: 'merging' }, 'Succeeded · merging'],
    ['needs review', { merge_state: 'needs_review' }, 'Succeeded · needs your review'],
    ['merge failed', { merge_state: 'merge_failed' }, 'Succeeded · merge failed'],
    ['merged', { merge_state: 'merged' }, 'Merged'],
  ])('reads "%s"', async (_n, card, label) => {
    setup({ board: board(card as Partial<BoardCard>) })
    await waitFor(() => expect(screen.getByTestId('run-merge-status')).toHaveTextContent(label))
  })

  it('shows the summary and Retry merge of a failed merge, with the strip stage failed', async () => {
    m.runMerge.mockResolvedValue({ outcomes: [{ number: 42, outcome: 'merging', detail: '' }] })
    setup({ board: board({ merge_state: 'merge_failed', merge_summary: 'CI failed on lint' }), stages: [stage()] })
    expect(await screen.findByTestId('run-merge-summary')).toHaveTextContent('CI failed on lint')
    expect(screen.getByTestId('run-merge-status')).toHaveAttribute('data-merge', 'failed')
    expect(screen.getByRole('button', { name: 'Send back to Coder' })).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('run-retry-merge'))
    await waitFor(() => expect(m.runMerge).toHaveBeenCalledWith(expect.anything(), 'default', 42))
    expect(screen.getByTestId('flow-stage')).toHaveAttribute('data-state', 'failed')
  })

  it('disables Retry merge while the retry is pending, so a double click starts one request', async () => {
    let done: (v: unknown) => void = () => {}
    m.runMerge.mockReturnValue(new Promise((r) => { done = r }))
    setup({ board: board({ merge_state: 'merge_failed', merge_summary: 'CI failed on lint' }), stages: [stage()] })
    const btn = await screen.findByTestId('run-retry-merge')
    await userEvent.click(btn)
    await waitFor(() => expect(btn).toBeDisabled())
    await userEvent.click(btn)
    expect(m.runMerge).toHaveBeenCalledTimes(1)
    done({ outcomes: [{ number: 42, outcome: 'merging', detail: '' }] })
    await waitFor(() => expect(btn).toBeEnabled())
  })

  it('shows a placeholder badge and chip until the board loads', async () => {
    m.getWorkflowBoard.mockReturnValue(new Promise(() => {}))
    setup()
    m.getWorkflowBoard.mockReturnValue(new Promise(() => {}))
    expect(await screen.findByTestId('run-status-skeleton')).toBeInTheDocument()
    expect(screen.queryByTestId('run-merge-status')).toBeNull()
    expect(screen.getByTestId('flow-stage-skeleton')).toBeInTheDocument()
  })

  it('has no merge status when merging is off or the run has no PR (the header is as before)', async () => {
    setup({ board: board({ merge_state: 'merged' }, { merge_enabled: false }) })
    expect(await screen.findByTestId('run-header')).toBeInTheDocument()
    await waitFor(() => expect(m.getWorkflowBoard).toHaveBeenCalled())
    expect(screen.queryByTestId('run-merge-status')).toBeNull()
    expect(screen.queryByTestId('flow-stage')).toBeNull()
  })

  it('falls back to the merge stages of an old board card without merge data', async () => {
    setup({ board: board({}), stages: [stage({ status: 'succeeded', summary: null })] })
    await waitFor(() => expect(screen.getByTestId('run-merge-status')).toHaveTextContent('Merged'))
  })
})

describe('merge and Prod verify in the flow strip', () => {
  it('adds Merge after Done, waiting before the merge starts', async () => {
    setup({ board: board({ merge_state: null }) })
    const stages = await screen.findAllByTestId('flow-stage')
    expect(stages).toHaveLength(1)
    expect(stages[0]).toHaveAttribute('data-stage', 'merge')
    expect(stages[0]).toHaveAttribute('data-state', 'pending')
  })

  it('adds Prod verify when the workflow has one, and scrolls to the Merge section on click', async () => {
    setup({
      board: board({ merge_state: 'merged', verify: { seq: 5, status: 'running' } as never }, { prod_verify: true }),
      stages: [stage({ status: 'succeeded' })],
    })
    await waitFor(() => expect(screen.getAllByTestId('flow-stage')).toHaveLength(2))
    const [mergeStage, verify] = screen.getAllByTestId('flow-stage')
    expect(mergeStage).toHaveAttribute('data-state', 'done')
    expect(verify).toHaveAttribute('data-stage', 'verify')
    expect(verify).toHaveAttribute('data-state', 'running')
    await userEvent.click(mergeStage)
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled()
  })

  it('marks Merge not needed for a finished run without a PR', async () => {
    setup({ board: board({}), pr: null })
    await waitFor(() => expect(screen.getByTestId('flow-stage')).toHaveAttribute('data-state', 'skipped'))
  })
})

describe('the parallel group node', () => {
  it('is one node with a count that opens to the list', async () => {
    const detail = setup()
    expect(await screen.findByTestId('flow-group-node')).toHaveTextContent('4 reviewers')
    const reviewers = detail.record.steps.filter((s) => s.role === 'reviewer')
    const before = screen.getAllByTestId('flow-chip').length
    await userEvent.click(screen.getByTestId('flow-group-node'))
    expect(screen.getAllByTestId('flow-chip').length).toBe(before + new Set(reviewers.map((r) => r.node_id)).size)
    expect(screen.getByTestId('flow-group-node')).toHaveAttribute('aria-expanded', 'true')
  })
})

describe('the run story', () => {
  it('renders each sentence as a link to its step and replaces the "after N steps" line', async () => {
    setup({
      story: [
        { text: 'Planned as medium risk.', step_id: '02-planner', anchor: null },
        { text: 'Opened PR #201, but the merge failed.', step_id: null, anchor: 'merge' },
      ],
    })
    const story = await screen.findByTestId('run-story')
    expect(story).toHaveTextContent('Planned as medium risk. Opened PR #201, but the merge failed.')
    expect(screen.queryByText(/after \d+ steps/)).toBeNull()
    await userEvent.click(within(story).getByText('Planned as medium risk.'))
    await waitFor(() => expect(window.location.hash).toBe('#step-02-planner'))
  })

  it('keeps the old line for a record without a story', async () => {
    setup({ story: undefined })
    expect(await screen.findByTestId('run-outcome')).toHaveTextContent(/after \d+ steps/)
  })
})
