import { fireEvent, render, screen } from '@testing-library/react'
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

  it('renders nothing without decisions', () => {
    const { container } = render(<DecisionsCard decisions={[]} />)
    expect(container).toBeEmptyDOMElement()
  })
})
