import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import { QuestionOptions } from '@/features/review/QuestionOptions'
import { ReviewAnswers } from '@/features/review/ReviewForm'
import { NOT_DONE_CHOICES } from '@/features/review/lib'
import { api } from '@/lib/api/client'
import type { PlannerOutput, RunRecord, StepReview } from '@/lib/api/types'
import { FlowStrip } from './FlowStrip'
import type { StageNode } from './lib/model'
import { PlannerView } from './StepSections'
import { holdUntil, WebAccessBanner } from './WebAccessBanner'
import { WhereToLook } from './WhereToLook'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { answerWebAccess: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => vi.resetAllMocks())

const stage = (over: Partial<StageNode>): StageNode => ({ id: 'verify', name: 'Prod verify', state: 'pending', stateLabel: 'waiting', ...over })
const cols = [{ id: 'c1', title: 'Coder', group: false, nodes: [{ nodeId: 'n1', stepId: '01-coder', type: 'agent', name: 'Coder', state: 'done' }] }]

describe('FlowStrip stages', () => {
  it('a stage with nothing to open is aria-disabled and a click does nothing', async () => {
    const onStage = vi.fn()
    render(<FlowStrip columns={cols as never} status="succeeded" onSelect={() => {}} stages={[stage({ canOpen: false })]} onStage={onStage} />)
    const chip = screen.getByTestId('flow-stage')
    expect(chip).toHaveAttribute('aria-disabled', 'true')
    expect(chip).toHaveAttribute('title', 'Prod verify has not started yet')
    await userEvent.click(chip)
    expect(onStage).not.toHaveBeenCalled()
  })

  it('a Merge chip with no Merge section yet is muted too', async () => {
    const onStage = vi.fn()
    render(<FlowStrip columns={cols as never} status="succeeded" onSelect={() => {}} stages={[stage({ id: 'merge', name: 'Merge', canOpen: false })]} onStage={onStage} />)
    const chip = screen.getByTestId('flow-stage')
    expect(chip).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(chip)
    expect(onStage).not.toHaveBeenCalled()
  })

  it('a stage with a target opens it', async () => {
    const onStage = vi.fn()
    render(<FlowStrip columns={cols as never} status="succeeded" onSelect={() => {}} stages={[stage({ canOpen: true })]} onStage={onStage} />)
    await userEvent.click(screen.getByTestId('flow-stage'))
    expect(onStage).toHaveBeenCalledWith('verify')
  })

  it('shows a placeholder chip while the board loads', () => {
    render(<FlowStrip columns={cols as never} status="succeeded" onSelect={() => {}} stagesPending />)
    expect(screen.getByTestId('flow-stage-skeleton')).toBeInTheDocument()
  })
})

describe('WhereToLook', () => {
  const block = { outside_plan: ['a.md', 'b.md'], shared: [], tests_removed: [], rounds: [], file_steps: { 'a.md': '03-coder' } }
  it('a file with no step is plain text, not a button', () => {
    render(<WhereToLook block={block as never} onGotoStep={() => {}} />)
    expect(screen.getAllByTestId('wtl-file')).toHaveLength(1)
    expect(screen.getByTestId('wtl-file-plain')).toHaveTextContent('b.md')
  })
})

describe('QuestionOptions Other toggle', () => {
  function Host() {
    const [a, setA] = useState('')
    return (
      <QuestionOptions index={0} item={{ id: 'q', question: 'Which?', recommended: null, options: [{ id: 'x', label: 'X', description: '' }] }} answer={a} onAnswer={setA} labelledBy="l" />
    )
  }
  it('closes the field and drops the typed text', async () => {
    render(<Host />)
    await userEvent.click(screen.getByTestId('option-0-other'))
    await userEvent.type(screen.getByTestId('answer-0'), 'mine')
    await userEvent.click(screen.getByTestId('option-0-other'))
    expect(screen.queryByTestId('answer-0')).not.toBeInTheDocument()
    expect(screen.getByTestId('option-0-other')).toHaveAttribute('aria-pressed', 'false')
  })
})

describe('answered overlap review', () => {
  it('lists the tickets that already do the change above the choice', () => {
    const review = {
      kind: 'overlap', questions: [], answers: ['wait'], note: '', closed: false, answered_at: '2026-12-10T00:00:00Z', answered_by: 'me', answer_source: 'ui',
      overlaps: [{ ticket: 12, files: ['a.py'], kind: 'same_change', note: 'the same fix' }],
    } as unknown as StepReview
    render(<MemoryRouter><ReviewAnswers review={review} /></MemoryRouter>)
    expect(screen.getByTestId('review-overlaps-answered')).toHaveTextContent('#12 already does the same fix')
    expect(screen.getByTestId('review-overlap-answer')).toHaveTextContent('Choice: Wait')
  })
  it("the won't-fix hint says the note is optional", () => {
    expect(NOT_DONE_CHOICES.find((c) => c.value === 'wontfix')?.hint).toContain('Your note, if any, is the reason')
  })
})

describe('PlannerView questions', () => {
  it('shows each option and marks the recommended one', () => {
    const planner = {
      plan_md: 'plan', risk: { level: 'low', note: '' }, next: 'ask', research_questions: [],
      questions: [
        { id: 'a', question: 'Which db?', recommended: 'a1', options: [{ id: 'a0', label: 'SQLite', description: 'simple' }, { id: 'a1', label: 'Postgres', description: '' }] },
        'A plain question',
      ],
    } as unknown as PlannerOutput
    renderWithProviders(<PlannerView planner={planner} />)
    const opts = screen.getByTestId('planner-options-0')
    expect(opts).toHaveTextContent('SQLite')
    expect(opts).toHaveTextContent('simple')
    expect(screen.getAllByTestId('planner-recommended')).toHaveLength(1)
    expect(screen.getByTestId('planner-recommended').closest('li')).toHaveTextContent('Postgres')
    expect(screen.getByText('A plain question')).toBeInTheDocument()
  })
})

describe('WebAccessBanner', () => {
  const req = (host: string, over = {}) => ({ id: host, host, url: `https://${host}/`, tool: 'WebFetch', role: 'coder', step_id: null, node_name: 'Coder', reason: 'docs', source: 'hook', status: 'open', pattern: null, created_at: '2026-12-13T10:00:00Z', answered_at: null, ...over })
  const record = (reqs: unknown[]) => ({ ticket: '7', seq: 1, status: 'running', issue: { number: 7 }, web_requests: reqs }) as unknown as RunRecord
  function renderBanner(r: RunRecord) {
    const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/r/test']}><Routes><Route path="/r/:repo" element={<WebAccessBanner record={r} />} /></Routes></MemoryRouter>
      </QueryClientProvider>,
    )
  }

  it('has no default answer: Send stays off until every host is answered', async () => {
    renderBanner(record([req('a.example.org'), req('b.example.org')]))
    const send = screen.getByTestId('web-access-send')
    expect(send).toBeDisabled()
    expect(screen.getByTestId('web-access-pick')).toBeInTheDocument()
    const runs = screen.getAllByTestId('web-pick-run')
    await userEvent.click(runs[0])
    expect(send).toBeDisabled()
    await userEvent.click(runs[1])
    expect(send).toBeEnabled()
  })

  it('stays disabled after sending until the request leaves', async () => {
    m.answerWebAccess.mockResolvedValue({})
    renderBanner(record([req('a.example.org')]))
    await userEvent.click(screen.getByTestId('web-pick-deny'))
    await userEvent.click(screen.getByTestId('web-access-send'))
    await waitFor(() => expect(m.answerWebAccess).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.getByTestId('web-access-send')).toBeDisabled())
    await userEvent.click(screen.getByTestId('web-access-send'))
    expect(m.answerWebAccess).toHaveBeenCalledTimes(1)
  })

  it('says how long the call is held, and hides the line once that time has passed', () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    try {
      vi.setSystemTime(new Date('2026-12-13T10:05:00Z'))
      renderBanner(record([req('a.example.org')]))
      expect(screen.getByTestId('web-access-hold')).toHaveTextContent(/waits until about .*then the step pauses/)
      cleanup()
      vi.setSystemTime(new Date('2026-12-13T10:30:00Z'))
      renderBanner(record([req('a.example.org')]))
      expect(screen.queryByTestId('web-access-hold')).toBeNull()
    } finally {
      vi.useRealTimers()
    }
    expect(holdUntil([{ source: 'hook', created_at: '2026-12-13T10:00:00Z' }])?.toISOString()).toBe('2026-12-13T10:10:00.000Z')
    expect(holdUntil([{ source: 'plan', created_at: '2026-12-13T10:00:00Z' }])).toBeNull()
  })
})
