import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { LaneStep } from '@/lib/api/types'
import { LaneSteps } from './LaneSteps'

const step = (n: number, over: Partial<LaneStep> = {}): LaneStep => ({
  n, title: `Step ${n}`, status: 'pending', step: '03-coder', before: null, commit: null, session_done: false, summary: '', handoff: null,
  started_at: null, finished_at: null, duration_ms: null, cost_usd: 0, ...over,
})

describe('LaneSteps (#1583)', () => {
  it('draws nothing without steps', () => {
    const { container } = render(<LaneSteps steps={[]} />)
    expect(container).toBeEmptyDOMElement()
    const { container: c2 } = render(<LaneSteps steps={undefined} />)
    expect(c2).toBeEmptyDOMElement()
  })

  it('lists each step in order with its state, commit, time and cost', () => {
    render(<LaneSteps steps={[
      step(1, { title: 'Post page', status: 'succeeded', commit: '0600dbc0f1a2b3c4', duration_ms: 1_200_000, cost_usd: 2.4 }),
      step(2, { title: 'Move a note (#72)', status: 'failed', duration_ms: 30_000, cost_usd: 0.5 }),
      step(3, { title: 'Last' }),
    ]} />)
    const rows = screen.getAllByTestId('lane-step')
    expect(rows.map((r) => r.getAttribute('data-status'))).toEqual(['succeeded', 'failed', 'pending'])
    expect(within(rows[0]).getByText('1. Post page')).toBeInTheDocument()
    expect(within(rows[0]).getByText('Succeeded')).toBeInTheDocument() // the label of the icon, for a screen reader
    expect(within(rows[0]).getByTestId('lane-step-commit')).toHaveTextContent('0600dbc')
    expect(within(rows[0]).getByTestId('lane-step-time')).toHaveTextContent('20m00s')
    expect(within(rows[0]).getByTestId('lane-step-cost')).toHaveTextContent('$2.40')
    expect(within(rows[1]).queryByTestId('lane-step-commit')).toBeNull()
    expect(within(rows[2]).queryByTestId('lane-step-time')).toBeNull() // a step that did not start has no time
    expect(within(rows[2]).queryByTestId('lane-step-cost')).toBeNull()
  })

  it('shows a running step with its time counting from its start', () => {
    render(<LaneSteps steps={[step(1, { status: 'running', started_at: new Date(Date.now() - 65_000).toISOString() })]} />)
    expect(screen.getByTestId('lane-step-time').textContent).toMatch(/^1m0\ds$/)
  })
})
