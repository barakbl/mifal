import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { TriageSuggestion, WorkflowSummary } from '@/lib/api/types'
import { BoardStep } from './BoardStep'

const board = (id: string, name: string) => ({ meta: { id, name, description: '', active_version: 1 } }) as unknown as WorkflowSummary
const BOARDS = [board('a', 'Alpha'), board('b', 'Beta')]
const SUGGESTION: TriageSuggestion = { board: 'a', reason: 'Because', confidence: 0.9, runner_ups: [{ board: 'b', confidence: 0.5 }] }
const noop = vi.fn()

describe('BoardStep without a suggestion', () => {
  it('shows the title, the no-suggestion line and the digits', () => {
    render(<BoardStep suggestion={null} boards={BOARDS} board={null} onPick={noop} />)
    expect(screen.getByRole('heading', { name: 'Pick a board' })).toBeInTheDocument()
    expect(screen.getByText(/Haiku had no suggestion/)).toBeInTheDocument()
    expect(screen.getAllByTestId('option-key').map((k) => k.textContent)).toEqual(['1', '2'])
  })

  it('embedded: no title, the line is there, and no digits (the form has no digit keys)', () => {
    render(<BoardStep suggestion={null} boards={BOARDS} board={null} onPick={noop} embedded />)
    expect(screen.queryByRole('heading', { name: 'Pick a board' })).toBeNull()
    expect(screen.getByText(/Haiku had no suggestion/)).toBeInTheDocument()
    expect(screen.queryByTestId('option-key')).toBeNull()
  })

  it('embedded and quiet: no "Haiku had no suggestion" line', () => {
    render(<BoardStep suggestion={null} boards={BOARDS} board={null} onPick={noop} embedded quiet />)
    expect(screen.queryByText(/Haiku had no suggestion/)).toBeNull()
    expect(screen.getAllByTestId('triage-board-option')).toHaveLength(2)
  })
})

describe('BoardStep with a suggestion', () => {
  it('numbers the suggested options, not when embedded', () => {
    const { unmount } = render(<BoardStep suggestion={SUGGESTION} boards={BOARDS} board="a" onPick={noop} />)
    expect(screen.getAllByTestId('option-key').map((k) => k.textContent)).toEqual(['1', '2'])
    unmount()
    render(<BoardStep suggestion={SUGGESTION} boards={BOARDS} board="a" onPick={noop} embedded />)
    expect(screen.queryByTestId('option-key')).toBeNull()
  })
})
