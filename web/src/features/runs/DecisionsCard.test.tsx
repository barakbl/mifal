import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Decision } from '@/lib/api/types'
import { DecisionsCard } from './StepSections'

const D: Decision[] = [
  { id: 'd1', title: 'Retry of POST /issues/batch', choice: 'Idempotency key', alternatives: ['No retry', 'Server-side dedupe'], reason: 'Clients retry on timeouts.', risk: 'high', reversible: false, kind: 'product' },
  { id: 'd2', title: 'Error format', choice: 'Problem JSON', alternatives: [], reason: '', risk: 'low', reversible: true, kind: 'technical' },
]

describe('DecisionsCard', () => {
  it('lists title, choice, risk and reversible', () => {
    render(<DecisionsCard decisions={D} />)
    expect(screen.getAllByTestId('decision')).toHaveLength(2)
    expect(screen.getByText('Retry of POST /issues/batch')).toBeInTheDocument()
    expect(screen.getByText('Idempotency key')).toBeInTheDocument()
    expect(screen.getAllByTestId('decision-risk').map((e) => e.getAttribute('data-risk'))).toEqual(['high', 'low'])
    expect(screen.getByText('Irreversible')).toBeInTheDocument()
    expect(screen.getByText('Reversible')).toBeInTheDocument()
    expect(screen.queryByText('Server-side dedupe')).toBeNull()
  })

  it('expands to the alternatives and the reason', () => {
    render(<DecisionsCard decisions={D} />)
    const btn = screen.getAllByRole('button')[0]
    expect(btn).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(btn)
    expect(btn).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Server-side dedupe')).toBeInTheDocument()
    expect(screen.getByText('Clients retry on timeouts.')).toBeInTheDocument()
  })

  it('marks a decision the Coder changed', () => {
    render(<DecisionsCard decisions={D} changes={[{ id: 'd2', new_choice: 'Plain text', why: 'The client cannot parse JSON' }]} />)
    expect(screen.getAllByTestId('decision-changed')).toHaveLength(1)
    fireEvent.click(screen.getAllByRole('button')[1])
    expect(screen.getByText(/Plain text/)).toBeInTheDocument()
    expect(screen.getByText(/The client cannot parse JSON/)).toBeInTheDocument()
  })

  it('shows one label per decision: how it was made (#1128)', () => {
    const base = { alternatives: [] as string[], reason: '', risk: 'low' as const, reversible: true, kind: 'product' as const }
    const ds: Decision[] = [
      { ...base, id: 'a', title: 'A', choice: 'Redis', source: 'ticket', settled_by: 'owner', settled_where: 'ticket' },
      { ...base, id: 'b', title: 'B', choice: 'JSON', source: 'ticket', settled_by: 'owner', settled_where: 'mifal' },
      { ...base, id: 'c', title: 'C', choice: 'YAML', source: 'ticket', settled_by: 'owner', settled_where: 'github', settled_by_login: 'alice' },
      { ...base, id: 'd', title: 'D', choice: 'Cache', source: 'ticket', settled_by: 'coder_decides', constraint: 'keep it under 200 ms' },
      { ...base, id: 'e', title: 'E', choice: 'Plain', source: 'ticket', settled_by: 'skipped' },
      { ...base, id: 'f', title: 'F', choice: 'Retry', source: 'plan', settled_by: 'planner' },
      { ...base, id: 'g', title: 'G', choice: 'Go', source: 'ticket', settled_by: 'planner', note: 'this workflow cannot ask' },
      { ...base, id: 'h', title: 'H', choice: 'Old' },
    ]
    render(<DecisionsCard decisions={ds} />)
    expect(screen.getAllByTestId('decision-settled').map((e) => e.textContent)).toEqual([
      'You answered in the ticket', 'You answered in mifal', 'You answered on GitHub as @alice',
      'The Coder decided (you handed it over): keep it under 200 ms', 'Skipped: the Planner chose',
      'The Planner decided', 'The Planner decided (this workflow cannot ask)',
    ])
    expect(screen.getAllByTestId('decision-ticket')).toHaveLength(6)  // not the plan's own, not the old one
    expect(within(screen.getAllByTestId('decision')[7]).queryByTestId('decision-settled')).toBeNull()
  })

  it('renders nothing without decisions', () => {
    const { container } = render(<DecisionsCard decisions={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('marks a ticket decision that has no settled label', () => {
    render(<DecisionsCard decisions={[{ ...D[1], source: 'ticket' }]} />)
    expect(screen.getByTestId('decision-ticket')).toBeInTheDocument()
    expect(screen.queryByTestId('decision-settled')).toBeNull()
  })
})
