import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { StudioState } from '@/lib/api/types'
import { BudgetBar, budgetMeter } from './BudgetBar'

const state = (spent: number, paused = false): StudioState => ({
  ticket: '1', seq: 1, status: 'waiting', stage: 'options', budget_usd: 10, spent_usd: spent, remaining_usd: 10 - spent, paused, jobs: [], options: [],
})

describe('BudgetBar', () => {
  it('is quiet below 80 %', () => {
    render(<BudgetBar s={state(2)} parked onRaise={() => {}} />)
    expect(screen.queryByTestId('design-near-cap')).toBeNull()
    expect(budgetMeter(state(2)).tone).toBe('ok')
  })
  it('warns near the cap', () => {
    render(<BudgetBar s={state(8.5)} parked onRaise={() => {}} />)
    expect(screen.getByTestId('design-near-cap')).toHaveTextContent('Nearly at the cap')
    expect(screen.getByTestId('design-budget')).toHaveAttribute('data-tone', 'warn')
  })
  it('is paused at the cap with Raise budget', () => {
    const raise = vi.fn()
    render(<BudgetBar s={state(10, true)} parked onRaise={raise} />)
    expect(screen.getByTestId('design-paused')).toBeInTheDocument()
    fireEvent.click(screen.getByTestId('raise-budget-inline'))
    expect(raise).toHaveBeenCalled()
  })
  it('shows the phase, steps and elapsed time of a running job', () => {
    const job = { id: 'j', kind: 'build', status: 'running', model: null, started_at: new Date().toISOString(), ended_at: null, duration_ms: null, cost_usd: 0.5, cap_usd: 5, num_turns: 4, prompt_file: null, output_file: null, error: null, phase: 'selfcheck' } as StudioState['jobs'][number]
    render(<BudgetBar s={{ ...state(2), jobs: [job] }} parked onRaise={() => {}} />)
    const live = screen.getByTestId('budget-live')
    expect(live).toHaveTextContent('Checking its own work')
    expect(live).toHaveTextContent('4 steps')
    expect(live).toHaveTextContent('elapsed')
  })
})
