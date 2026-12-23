import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { makeModelComparison } from './fixtures'
import { ModelComparison } from './ModelComparison'

describe('ModelComparison', () => {
  it('shows the two groups next to each other with their numbers', () => {
    renderWithProviders(<ModelComparison comparison={makeModelComparison()} />)
    expect(screen.getByTestId('model-group-opus')).toHaveTextContent('Opus by the tip · 12 runs')
    expect(screen.getByTestId('model-group-sonnet')).toHaveTextContent('Stays on Sonnet · 6 runs')
    expect(screen.getByTestId('model-opus-one-round')).toHaveTextContent('60%')
    expect(screen.getByTestId('model-sonnet-rounds')).toHaveTextContent('2.5')
    expect(screen.getByTestId('model-opus-coder-cost')).toHaveTextContent('$1.80')
    expect(screen.getByTestId('model-opus-run-cost')).toHaveTextContent('$4.20')
    expect(screen.getByTestId('model-opus-run-time')).toBeInTheDocument()
  })

  it('says "too few runs to tell" for a group under 10 runs and counts the runs left out', () => {
    renderWithProviders(<ModelComparison comparison={makeModelComparison()} />)
    expect(screen.getByTestId('model-few-sonnet')).toHaveTextContent('too few runs to tell')
    expect(screen.queryByTestId('model-few-opus')).toBeNull()
    expect(screen.getByTestId('model-verdict')).toHaveTextContent('Too few runs to tell')
    expect(screen.getByTestId('model-excluded')).toHaveTextContent('2 runs left out')
  })

  it('has no verdict line when both groups have enough runs', () => {
    const c = makeModelComparison()
    renderWithProviders(<ModelComparison comparison={{ ...c, enough: true, groups: c.groups.map((g) => ({ ...g, enough: true, runs: 10 })) }} />)
    expect(screen.queryByTestId('model-verdict')).toBeNull()
    expect(screen.queryByTestId('model-few-sonnet')).toBeNull()
  })

  it('explains an empty period', () => {
    renderWithProviders(<ModelComparison comparison={{ groups: [], owner_excluded: 0, enough: false }} />)
    expect(screen.getByTestId('model-empty')).toHaveTextContent('Set “Use the Planner’s model tip” to Compare')
  })
})
