import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import type { Decision, DecisionHold, StepDetail, StepRecord } from '@/lib/api/types'
import { DecisionsHold, plannerStep } from './DecisionsHold'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDecisionsHold: vi.fn(), approveDecisions: vi.fn(), changeDecision: vi.fn(), getStep: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const decision = (id: string, over: Partial<Decision> = {}): Decision => ({
  id, title: `Decision ${id}`, choice: 'Use SQLite', alternatives: ['Use Postgres', 'Use DuckDB'], reason: 'Simple.', risk: 'high', reversible: false, kind: 'technical', ...over,
})
const stepRec = (id: string, index: number, role: string, status = 'succeeded') => ({ id, index, role, node_type: 'agent', status }) as unknown as StepRecord
const STEPS = [stepRec('02-planner', 2, 'planner'), stepRec('04-coder', 4, 'coder')]
const hold = (over: Partial<DecisionHold> = {}): DecisionHold => ({ pending: 2, approved: false, ids: ['d1', 'd2'], ...over })

function open(h: DecisionHold, decisions: Decision[] = [decision('d1'), decision('d2', { title: 'Second one' }), decision('d3', { risk: 'low' })]) {
  m.getDecisionsHold.mockResolvedValue(h)
  m.getStep.mockResolvedValue({ planner: { decisions } } as unknown as StepDetail)
  const onSelectSeq = vi.fn()
  renderWithProviders(<DecisionsHold ticket="7" seq={2} steps={STEPS} onSelectSeq={onSelectSeq} />)
  return { onSelectSeq }
}

beforeEach(() => vi.resetAllMocks())

describe('plannerStep', () => {
  it('is the latest planner step that succeeded', () => {
    expect(plannerStep([stepRec('01-planner', 1, 'planner'), stepRec('05-planner', 5, 'planner'), stepRec('06-planner', 6, 'planner', 'failed')])?.id).toBe('05-planner')
    expect(plannerStep([stepRec('04-coder', 4, 'coder')])).toBeNull()
  })
})

describe('DecisionsHold', () => {
  it('lists the held high-risk decisions only, with Approve and Change', async () => {
    open(hold())
    expect(await screen.findByTestId('decisions-hold')).toHaveTextContent('Waiting for your approval')
    expect(screen.getByTestId('decisions-hold-count')).toHaveTextContent('2 high-risk decisions')
    expect(await screen.findAllByTestId('held-decision')).toHaveLength(2)
    expect(screen.getByTestId('approve-decisions')).toBeEnabled()
    expect(screen.getByTestId('change-d1')).toBeInTheDocument()
  })

  it('Approve posts and the card goes away', async () => {
    open(hold())
    m.approveDecisions.mockResolvedValue(hold({ pending: 0, approved: true }))
    m.getDecisionsHold.mockResolvedValueOnce(hold()).mockResolvedValue(hold({ pending: 0, approved: true })) // the server says so after the approval
    await userEvent.click(await screen.findByTestId('approve-decisions'))
    await waitFor(() => expect(m.approveDecisions).toHaveBeenCalledWith('test', '7', 2))
    await waitFor(() => expect(screen.queryByTestId('decisions-hold')).not.toBeInTheDocument())
  })

  it('Change opens the alternatives, sends the choice and the note, and moves to the new run', async () => {
    const { onSelectSeq } = open(hold())
    m.changeDecision.mockResolvedValue({ seq: 3 })
    await userEvent.click(await screen.findByTestId('change-d1'))
    expect(screen.getByTestId('send-change-d1')).toBeDisabled()
    expect(screen.getByTestId('alt-d1-0')).toHaveTextContent('Use Postgres')
    await userEvent.click(screen.getByTestId('alt-d1-1'))
    await userEvent.type(screen.getByTestId('note-d1'), 'We run DuckDB elsewhere')
    await userEvent.click(screen.getByTestId('send-change-d1'))
    await waitFor(() => expect(m.changeDecision).toHaveBeenCalledWith('test', '7', 2, 'd1', { choice: 'Use DuckDB', note: 'We run DuckDB elsewhere' }))
    await waitFor(() => expect(onSelectSeq).toHaveBeenCalledWith(3))
  })

  it('"Other" sends the typed choice', async () => {
    open(hold())
    m.changeDecision.mockResolvedValue({ seq: 3 })
    await userEvent.click(await screen.findByTestId('change-d2'))
    await userEvent.click(screen.getByTestId('alt-d2-other'))
    await userEvent.type(screen.getByTestId('other-d2'), 'Flat files')
    await userEvent.click(screen.getByTestId('send-change-d2'))
    await waitFor(() => expect(m.changeDecision).toHaveBeenCalledWith('test', '7', 2, 'd2', { choice: 'Flat files', note: '' }))
  })

  it('an unreadable plan says so and can still be approved', async () => {
    m.getDecisionsHold.mockResolvedValue(hold({ pending: 1, unreadable: true, ids: [] }))
    m.getStep.mockRejectedValue(new Error('no plan'))
    renderWithProviders(<DecisionsHold ticket="7" seq={2} steps={STEPS} onSelectSeq={vi.fn()} />)
    expect(await screen.findByTestId('decisions-hold-unreadable')).toHaveTextContent('Could not read the plan')
    expect(screen.queryAllByTestId('held-decision')).toHaveLength(0)
    expect(screen.getByTestId('approve-decisions')).toBeEnabled()
  })

  it('shows nothing when nothing is held or it is approved', async () => {
    open(hold({ pending: 0, approved: true }))
    await waitFor(() => expect(m.getDecisionsHold).toHaveBeenCalled())
    expect(screen.queryByTestId('decisions-hold')).not.toBeInTheDocument()
  })
})
