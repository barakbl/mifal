import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { makeEffortComparison } from './fixtures'
import { EffortComparison } from './EffortComparison'

describe('EffortComparison', () => {
  it('shows the three groups with their numbers and the verdict', () => {
    renderWithProviders(<EffortComparison comparison={makeEffortComparison()} />)
    expect(screen.getByTestId('effort-group-hard_high')).toHaveTextContent('Hard, on high · 24 runs')
    expect(screen.getByTestId('effort-hard_high-one-round')).toHaveTextContent('50%')
    expect(screen.getByTestId('effort-hard_medium-rounds')).toHaveTextContent('2.3')
    expect(screen.getByTestId('effort-hard_high-coder-cost')).toHaveTextContent('$0.90')
    expect(screen.getByTestId('effort-hard_high-failed')).toHaveTextContent('10%')
    expect(screen.getByTestId('effort-group-easy')).toHaveTextContent('Easy · 8 runs')
    expect(screen.getByTestId('effort-verdict')).toHaveTextContent('25 points higher than on medium: more than chance')
  })

  it('marks older runs as default effort and says when a group has too few runs', () => {
    renderWithProviders(<EffortComparison comparison={makeEffortComparison()} />)
    expect(screen.getByTestId('effort-default-hard_medium')).toHaveTextContent('default effort: 12 of 30')
    expect(screen.queryByTestId('effort-default-hard_high')).toBeNull()
    expect(screen.getByTestId('effort-few-easy')).toHaveTextContent('not enough runs yet')
    expect(screen.queryByTestId('effort-few-hard_high')).toBeNull()
  })

  it('counts the runs left out set by hand or at low effort', () => {
    renderWithProviders(<EffortComparison comparison={makeEffortComparison()} />)
    expect(screen.getByTestId('effort-excluded')).toHaveTextContent('2 runs left out')
  })

  it('says could be chance, and not enough runs yet', () => {
    const { unmount } = renderWithProviders(<EffortComparison comparison={makeEffortComparison({ difference: 'could_be_chance', difference_points: 5 })} />)
    expect(screen.getByTestId('effort-verdict')).toHaveTextContent('could be chance')
    unmount()
    renderWithProviders(<EffortComparison comparison={makeEffortComparison({ difference: 'not_enough', difference_points: null, owner_excluded: 0 })} />)
    expect(screen.getByTestId('effort-verdict')).toHaveTextContent('Not enough runs yet')
    expect(screen.queryByTestId('effort-excluded')).toBeNull()
  })

  it('has an empty state', () => {
    renderWithProviders(<EffortComparison comparison={{ groups: [], owner_excluded: 0, difference: 'not_enough', difference_points: null }} />)
    expect(screen.getByTestId('effort-empty')).toHaveTextContent('No finished run with a Planner tip')
  })

  it('says which model the numbers belong to and counts the other models apart (#1349)', () => {
    const old = makeEffortComparison({ model: 'claude-sonnet-5-5' })
    renderWithProviders(<EffortComparison comparison={makeEffortComparison({ model: 'claude-sonnet-5-6', other_models: [old] })} />)
    expect(screen.getByTestId('effort-model')).toHaveTextContent('Numbers for the Coder on Sonnet 5.6')
    expect(screen.getByTestId('effort-other-model')).toHaveTextContent('Coder on Sonnet 5.5')
  })
})
