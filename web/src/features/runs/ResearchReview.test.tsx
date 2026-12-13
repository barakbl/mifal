import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { StatusBadge } from '@/components/run-status'
import { installMemoryStorage } from '@/features/review/testStorage'
import { api } from '@/lib/api/client'
import type { ResearchAgentRecord, ResearchItem, RunDetail, StepDetail, StepRecord, StepReview } from '@/lib/api/types'
import { at, buildRun, buildSteps, columns, stepDetail, trace } from './fixtures'
import { RunView } from './RunView'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getRun: vi.fn(), listRuns: vi.fn(), getRunEvents: vi.fn(), getStep: vi.fn(), getTrace: vi.fn(), getStepFile: vi.fn(),
      cancelIssue: vi.fn(), retryIssue: vi.fn(), getWorkflowBoard: vi.fn(), listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(),
      answerReview: vi.fn(), closeReview: vi.fn(), moveIssue: vi.fn(),
    },
  }
})
const onTraceListeners = new Set<(e: unknown) => void>()
vi.mock('@/lib/api/events', () => ({ onTrace: (l: (e: unknown) => void) => { onTraceListeners.add(l); return () => onTraceListeners.delete(l) } }))

const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const tokens = { input: 0, output: 0, cache_read: 0, cache_write: 0 }

const agent = (i: number, over: Partial<ResearchAgentRecord> = {}): ResearchAgentRecord => ({
  index: i, question: `Question ${i}?`, status: 'succeeded', model: 'claude-opus-5-5', effort: 'high', started_at: at(60), finished_at: at(100),
  duration_ms: 40_000, cost_usd: 0.31, tokens, num_turns: 6, summary: '', error: null, dir: `agents/0${i}`, sources: 1, ...over,
})
const items: ResearchItem[] = [
  { index: 1, question: 'Question 1?', finding: { answer_md: 'The **API** is rate limited to 10 rps.', confidence: 'high', sources: [{ title: 'Provider docs', url: 'https://example.invalid/docs' }, { title: 'Bad', url: 'javascript:alert(1)' }] } },
  { index: 2, question: 'Question 2?', finding: null },
  { index: 3, question: 'Question 3?', finding: null },
]

function mk(over: Omit<Partial<StepRecord>, 'files'> & { files?: Partial<StepRecord['files']> }): StepRecord {
  const base = buildSteps()[1]
  return { ...base, ...over, files: { ...base.files, ...(over.files ?? {}) } } as StepRecord
}

const review: StepReview = {
  kind: 'questions', questions: ['Which date format?', 'UTC or local?'], source_step: '02-planner', instructions: 'Short answers are fine.',
  comment_id: 5, comment_at: at(110), answers: [], note: '', answered_at: null, answered_by: null, answer_source: null, closed: false,
  comment_url: null,
}

function detailFor(steps: StepRecord[], status: RunDetail['record']['status'], extra: Partial<RunDetail['record']> = {}): RunDetail {
  const base = buildRun({ status, finished_at: null, duration_ms: null, ...extra }, steps)
  return {
    ...base,
    columns: [
      ...columns.filter((c) => c.id === 'node:planner'),
      { id: 'node:research', kind: 'node', title: 'Research', node_ids: ['research'], node_type: 'research', count: 0 },
      { id: 'review', kind: 'review', title: 'Review', node_ids: ['review'], node_type: 'review', count: 0 },
    ],
  }
}

const planner = mk({ id: '02-planner', index: 2, node_id: 'planner', node_name: 'Planner', files: { output: 'output.md' } })
const research = mk({
  id: '03-research', index: 3, node_id: 'research', node_type: 'research', node_name: 'Research', role: 'researcher', model: 'claude-opus-5-5', effort: 'high',
  status: 'running', outcome: null, finished_at: null, duration_ms: null, summary: '', cost_usd: 0.62,
  agents: [agent(1), agent(2, { status: 'running', finished_at: null, duration_ms: null, cost_usd: 0.1 }), agent(3, { status: 'failed', error: 'Timed out', sources: 0 })],
  files: { output: null, trace: null, prompt: null },
})
const reviewStep = mk({
  id: '04-planner-questions', index: 4, node_id: 'review', node_type: 'review', node_name: 'Planner questions', role: null, model: null, agent: null,
  status: 'waiting', outcome: null, finished_at: null, duration_ms: null, summary: '', cost_usd: 0, review, files: { output: 'output.md', prompt: null, trace: null },
})

function setup(detail: RunDetail, stepDetails: Record<string, Partial<StepDetail>> = {}, entry?: string) {
  m.getRun.mockResolvedValue(detail)
  m.listRuns.mockResolvedValue([])
  m.getRunEvents.mockResolvedValue([])
  m.getStep.mockImplementation(async (_r: string, _t: string, _s: number, id: string) => stepDetail(detail.record.steps.find((s) => s.id === id)!, stepDetails[id] ?? {}))
  m.getTrace.mockResolvedValue({ entries: [], next_offset: 0, done: false })
  m.getStepFile.mockResolvedValue('file text')
  renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={() => {}} />, entry)
}

beforeEach(() => {
  vi.resetAllMocks()
  onTraceListeners.clear()
  installMemoryStorage()
  window.history.replaceState(null, '', '/')
})

describe('waiting status', () => {
  it('renders "Waiting for you" with its own style', () => {
    renderWithProviders(<StatusBadge status="waiting" />)
    expect(screen.getByText('Waiting for you')).toBeInTheDocument()
  })

  it('run header: waiting note, risk, Answer button, flow chip and the waiting step expanded', async () => {
    const steps = [buildSteps()[0], planner, research, reviewStep].map((s) => (s.id === '03-research' ? { ...s, status: 'succeeded' as const, outcome: 'done' as const } : s))
    setup(detailFor(steps, 'waiting', { risk: { level: 'high', note: 'Touches billing' }, waiting_step: '04-planner-questions' }))
    expect(await screen.findByTestId('waiting-note')).toHaveTextContent('Waiting for your answer')
    expect(screen.getByTestId('run-risk')).toHaveTextContent('Touches billing')
    expect(screen.getByTestId('run-risk-badge')).toHaveAttribute('data-risk', 'high')
    const chips = await screen.findAllByTestId('flow-chip')
    expect(chips.find((c) => c.getAttribute('data-state') === 'waiting')).toHaveAccessibleName('Planner questions: waiting for you')
    // the waiting review step is expanded by default and shows the inline form
    expect(await screen.findByTestId('review-step-waiting')).toBeInTheDocument()
    expect(m.getStep).toHaveBeenCalledWith('test', '42', 2, '04-planner-questions')
  })

  it('Answer in the header opens the review panel', async () => {
    const steps = [buildSteps()[0], planner, reviewStep]
    setup(detailFor(steps, 'waiting', { waiting_step: '04-planner-questions' }), { '04-planner-questions': { review, output: '1. Which date format?' } })
    await userEvent.click(await screen.findByTestId('run-answer'))
    expect(await screen.findByTestId('review-panel')).toBeInTheDocument()
  })

  it('the inbox link (#answer) opens the review panel at once', async () => {
    const steps = [buildSteps()[0], planner, reviewStep]
    setup(detailFor(steps, 'waiting', { waiting_step: '04-planner-questions' }), { '04-planner-questions': { review, output: '1. Which date format?' } }, '/r/test#answer')
    expect(await screen.findByTestId('review-panel')).toBeInTheDocument()
  })

  it('answered review step shows who answered, when and from where', async () => {
    const answered = { ...review, answers: ['ISO', 'UTC'], answered_at: at(500), answered_by: 'octocat', answer_source: 'github' as const }
    const step = { ...reviewStep, status: 'succeeded' as const, outcome: 'answered' as const, review: answered, finished_at: at(500) }
    setup(detailFor([buildSteps()[0], planner, step], 'running', { status: 'succeeded' }), { '04-planner-questions': { review: answered } })
    const rows = await screen.findAllByTestId('step-row')
    await userEvent.click(within(rows.find((r) => r.getAttribute('data-step') === '04-planner-questions')!).getByTestId('step-toggle'))
    expect(await screen.findByTestId('review-answered-by')).toHaveTextContent('Answered by @octocat on GitHub')
    expect(screen.getByText('ISO')).toBeInTheDocument()
  })
})

describe('planner step', () => {
  it('shows risk, next, questions and the plan; effort next to the model', async () => {
    const p = { ...planner, effort: 'medium' as const, model: 'claude-sonnet-4-5', status: 'running' as const, finished_at: null, outcome: null }
    setup(detailFor([buildSteps()[0], p], 'running'), {
      '02-planner': {
        planner: { plan_md: '## Plan\n\nDo the thing.', risk: { level: 'medium', note: 'Unknown API' }, next: 'research', research_questions: ['What is the rate limit?', 'Does it paginate?'], questions: [] },
      },
    })
    const view = await screen.findByTestId('planner-view')
    expect(within(view).getByTestId('planner-risk')).toHaveAttribute('data-risk', 'medium')
    expect(within(view).getByTestId('planner-next')).toHaveTextContent('Next: research')
    expect(within(view).getByText('What is the rate limit?')).toBeInTheDocument()
    expect(within(view).getByText('Do the thing.')).toBeInTheDocument()
    expect(screen.getByText('effort medium')).toBeInTheDocument()
  })
})

describe('research step', () => {
  it('swarm row in the timeline and per-question answers with sources, confidence and failure', async () => {
    setup(detailFor([buildSteps()[0], planner, research], 'running'), { '03-research': { research: items } })
    const row = await screen.findByTestId('swarm-row')
    expect(within(row).getAllByRole('listitem')).toHaveLength(3)
    expect(within(row).getByTestId('swarm-2')).toHaveAttribute('data-status', 'running')
    const view = await screen.findByTestId('research-view')
    expect(within(view).getByTestId('research-answer-1')).toHaveTextContent('rate limited to 10 rps')
    expect(within(view).getByTestId('research-confidence-1')).toHaveTextContent('High confidence')
    const link = within(view).getByRole('link', { name: 'Provider docs' })
    expect(link).toHaveAttribute('href', 'https://example.invalid/docs')
    expect(link).toHaveAttribute('rel', expect.stringContaining('noopener'))
    expect(link).toHaveAttribute('target', '_blank')
    expect(within(view).queryByRole('link', { name: 'Bad' })).not.toBeInTheDocument() // non-http urls are plain text
    expect(within(view).getByText('Researching…')).toBeInTheDocument()
    expect(within(view).getByRole('alert')).toHaveTextContent('Timed out')
  })

  it('agent Trace tab streams that agent only (getTrace with agent, matching trace events)', async () => {
    setup(detailFor([buildSteps()[0], planner, research], 'running'), { '03-research': { research: items } })
    await userEvent.click(await screen.findByTestId('agent-2-tab-trace'))
    await waitFor(() => expect(m.getTrace).toHaveBeenCalledWith('test', '42', 2, '03-research', 0, 500, 2))
    const calls = m.getTrace.mock.calls.length
    // an event of another agent is ignored, this agent's is followed
    for (const l of onTraceListeners) l({ type: 'trace', repo: 'test', ticket: '42', seq: 2, step: '03-research', offset: 5, agent: 1 })
    await new Promise((r) => setTimeout(r, 20))
    expect(m.getTrace.mock.calls.length).toBe(calls)
    m.getTrace.mockResolvedValue({ entries: trace.slice(0, 3), next_offset: 3, done: false })
    for (const l of onTraceListeners) l({ type: 'trace', repo: 'test', ticket: '42', seq: 2, step: '03-research', offset: 3, agent: 2 })
    await waitFor(() => expect(m.getTrace.mock.calls.length).toBeGreaterThan(calls))
    expect(await screen.findByTestId('trace-view')).toBeInTheDocument()
  })

  it('agent Prompt tab reads the agent file', async () => {
    setup(detailFor([buildSteps()[0], planner, research], 'running'), { '03-research': { research: items } })
    await userEvent.click(await screen.findByTestId('agent-1-tab-prompt'))
    await waitFor(() => expect(m.getStepFile).toHaveBeenCalledWith('test', '42', 2, '03-research', 'prompt.md', 1))
  })
})
