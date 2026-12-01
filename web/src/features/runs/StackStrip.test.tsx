import { screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { RunEvent, RunStack } from '@/lib/api/types'
import { ActivityFeed } from './ActivityFeed'
import { buildRun } from './fixtures'
import { RunView } from './RunView'
import { StackStrip } from './StackStrip'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getRun: vi.fn(), listRuns: vi.fn(), getRunEvents: vi.fn(), getStep: vi.fn(), getTrace: vi.fn(), getStepFile: vi.fn(),
      cancelIssue: vi.fn(), retryIssue: vi.fn(), rerunReviews: vi.fn(), sendBack: vi.fn(), getWorkflowBoard: vi.fn(), listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(),
    },
  }
})
vi.mock('@/lib/api/events', () => ({ onTrace: () => () => {} }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const STACK: RunStack = {
  on: { number: 11, title: 'Part 11', url: '', state: 'open', stack_state: 'ready_to_merge', run_seq: 2 },
  above: [
    { number: 13, title: 'Part 13', url: '', state: 'open', stack_state: 'coding', run_seq: 1 },
    { number: 14, title: 'Part 14', url: '', state: 'open', stack_state: 'waiting_slot', run_seq: null },
  ],
}

beforeEach(() => vi.resetAllMocks())

describe('the run page stack strip', () => {
  it('shows the blocker below and the runs above, each linked with its state', () => {
    renderWithProviders(<StackStrip stack={STACK} ticket="12" />)
    const strip = screen.getByTestId('stack-strip')
    const below = within(strip).getByTestId('stack-below-11')
    expect(below).toHaveAttribute('href', '/r/test/runs/11/2')
    expect(within(below).getByText('Ready to merge')).toBeInTheDocument()
    const above = within(strip).getByTestId('stack-above-13')
    expect(above).toHaveAttribute('href', '/r/test/runs/13/1')
    expect(within(above).getByText('Coding')).toBeInTheDocument()
    // a run that has not started has no page to link to
    expect(within(strip).getByTestId('stack-above-14').tagName).toBe('SPAN')
    // top of the stack first, this run in the middle, the blocker at the bottom
    const order = within(strip).getAllByRole('listitem').map((li) => li.textContent)
    expect(order[0]).toContain('#14')
    expect(order[1]).toContain('#13')
    expect(order[2]).toContain('This run')
    expect(order[3]).toContain('#11')
  })

  it('renders nothing for a run that is not part of a stack', () => {
    renderWithProviders(<StackStrip stack={{ on: null, above: [] }} ticket="12" />)
    expect(screen.queryByTestId('stack-strip')).not.toBeInTheDocument()
    renderWithProviders(<StackStrip stack={null} ticket="12" />)
    expect(screen.queryByTestId('stack-strip')).not.toBeInTheDocument()
  })

  it('is part of the run view', async () => {
    m.getRun.mockResolvedValue({ ...buildRun(), stack: STACK })
    m.listRuns.mockResolvedValue([])
    m.getRunEvents.mockResolvedValue([])
    renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={vi.fn()} />)
    expect(await screen.findByTestId('stack-strip')).toBeInTheDocument()
  })

  it('lists the restack and retarget events in the activity', async () => {
    const events: RunEvent[] = [
      { ts: '2026-11-18T12:00:00Z', type: 'stack.restacked', message: 'Restacked on abc1234', data: { sha: 'abc1234' } },
      { ts: '2026-11-18T12:05:00Z', type: 'stack.retargeted', message: 'Retargeted PR #7 to main', data: {} },
    ]
    m.getRunEvents.mockResolvedValue(events)
    renderWithProviders(<ActivityFeed ticket="12" seq={1} />)
    expect(await screen.findByText('Restacked on abc1234')).toBeInTheDocument()
    expect(screen.getByText('Retargeted PR #7 to main')).toBeInTheDocument()
  })
})
