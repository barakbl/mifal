import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { makePlannerComparison } from './fixtures'
import { PlannerComparison } from './PlannerComparison'
import { plannerVerdict } from './plannerVerdict'

describe('PlannerComparison', () => {
  it('shows the two groups next to each other with their numbers', () => {
    renderWithProviders(<PlannerComparison comparison={makePlannerComparison()} />)
    expect(screen.getByTestId('planner-group-boosted')).toHaveTextContent('Stronger Planner · 24 runs')
    expect(screen.getByTestId('planner-group-stays')).toHaveTextContent('Stays · 26 runs')
    expect(screen.getByTestId('planner-boosted-one-round')).toHaveTextContent('60%')
    expect(screen.getByTestId('planner-stays-rounds')).toHaveTextContent('2.2')
    expect(screen.getByTestId('planner-stays-failed')).toHaveTextContent('20%')
    expect(screen.getByTestId('planner-boosted-planner-cost')).toHaveTextContent('$1.40 · $1.30')
    expect(screen.getByTestId('planner-stays-rework-cost')).toHaveTextContent('$1.30 · $0.90')
    expect(screen.getByTestId('planner-boosted-run-cost')).toHaveTextContent('$3.10 · $2.90')
    expect(screen.getByTestId('planner-boosted-run-time')).toBeInTheDocument()
    expect(screen.getByTestId('planner-boosted-drift')).toHaveTextContent('10%')
    expect(screen.getByTestId('planner-stays-drift-over')).toHaveTextContent('40%')
    expect(screen.getByTestId('planner-drift-runs-stays')).toHaveTextContent('Drift known for 22 of 26 runs')
    expect(screen.queryByTestId('planner-few-boosted')).toBeNull()
  })

  it('says what the stronger Planner costs and what it saves, with the one-round difference', () => {
    renderWithProviders(<PlannerComparison comparison={makePlannerComparison()} />)
    expect(screen.getByTestId('planner-verdict')).toHaveTextContent('The stronger Planner costs $0.70 more per ticket and saves $0.90 of rework.')
    expect(screen.getByTestId('planner-verdict')).toHaveTextContent('20 points higher with it: more than chance.')
  })

  it('reads a negative saving as added rework, a negative extra cost as cheaper and chance as chance', () => {
    const c = makePlannerComparison({ extra_plan_cost_usd: -0.2, rework_saved_usd: -0.5, difference: 'could_be_chance', difference_points: -3 })
    expect(plannerVerdict(c)).toBe('The stronger Planner costs $0.20 less per ticket and adds $0.50 of rework. The one-round share is 3 points lower with it: could be chance.')
  })

  it('says "not enough runs yet" for a group under 20 runs and gives no cost verdict', () => {
    const c = makePlannerComparison()
    renderWithProviders(<PlannerComparison comparison={{ ...c, difference: 'not_enough', difference_points: null, extra_plan_cost_usd: null, rework_saved_usd: null, groups: [{ ...c.groups[0], runs: 5, enough: false }, c.groups[1]] }} />)
    expect(screen.getByTestId('planner-few-boosted')).toHaveTextContent('not enough runs yet')
    expect(screen.queryByTestId('planner-few-stays')).toBeNull()
    expect(screen.getByTestId('planner-verdict')).toHaveTextContent('Not enough runs yet')
    expect(screen.getByTestId('planner-verdict')).not.toHaveTextContent('costs')
  })

  it('shows dashes for numbers that are unknown (a group with no drift)', () => {
    const c = makePlannerComparison()
    const g = { ...c.groups[0], drift_runs: 0, median_drift: null, drift_over_share: null, avg_rework_cost_usd: null, median_rework_cost_usd: null }
    renderWithProviders(<PlannerComparison comparison={{ ...c, groups: [g, c.groups[1]] }} />)
    expect(screen.getByTestId('planner-boosted-drift')).toHaveTextContent('–')
    expect(screen.getByTestId('planner-boosted-drift-over')).toHaveTextContent('–')
    expect(screen.getByTestId('planner-boosted-rework-cost')).toHaveTextContent('–')
    expect(screen.getByTestId('planner-drift-runs-boosted')).toHaveTextContent('Drift known for 0 of 24 runs')
  })

  it('has the size split in a details element, closed by default, with the same rows and no hard/easy split', () => {
    renderWithProviders(<PlannerComparison comparison={makePlannerComparison()} />)
    const details = screen.getByTestId('planner-sizes') as HTMLDetailsElement
    expect(details.tagName).toBe('DETAILS')
    expect(details.open).toBe(false)
    expect(screen.getByTestId('planner-size-1-3-boosted')).toHaveTextContent('Stronger Planner · 9 runs')
    expect(screen.getByTestId('planner-size-1-3-boosted-one-round')).toHaveTextContent('60%')
    expect(screen.getByTestId('planner-size-9+-stays')).toHaveTextContent('not enough runs yet')
    expect(details).toHaveTextContent('Not split by the hard or easy tip')
    expect(screen.queryByTestId('planner-size-4-8')).toBeNull()
  })

  it('has no size split when no run has a first diff', () => {
    renderWithProviders(<PlannerComparison comparison={makePlannerComparison({ sizes: [] })} />)
    expect(screen.queryByTestId('planner-sizes')).toBeNull()
  })

  it('counts the runs left out', () => {
    renderWithProviders(<PlannerComparison comparison={makePlannerComparison({ own_excluded: 1 })} />)
    expect(screen.getByTestId('planner-excluded')).toHaveTextContent('1 run left out')
  })

  it('explains an empty period', () => {
    renderWithProviders(<PlannerComparison comparison={{ groups: [], sizes: [], own_excluded: 3, difference: 'not_enough', difference_points: null, extra_plan_cost_usd: null, rework_saved_usd: null }} />)
    expect(screen.getByTestId('planner-empty')).toHaveTextContent('Set “Stronger Planner” to Compare')
    expect(screen.getByTestId('planner-empty')).toHaveTextContent('3 runs were left out')
  })
})
