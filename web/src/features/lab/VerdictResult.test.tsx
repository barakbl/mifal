import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { labEnded } from './fixtures'
import { VerdictResult } from './VerdictResult'

const MINUTES = { id: 'plan_minutes', name: 'Planning time', unit: 'minutes', direction: 'lower' } as const

describe('the verdict of a measure where lower is better (#1460)', () => {
  const e = labEnded('clear', {
    id: 7, measure: MINUTES, min_difference: 0.5, limit_note: 'Time says nothing about the plan.',
    result: {
      ...labEnded('clear', { id: 7 }).result!, mean_difference: -1.5, low: -2.1, high: -0.9, limit_note: 'Time says nothing about the plan.',
      sides: { a: { tickets: 20, mean_measure: 4.1, mean_file_match: 0.61, mean_cost_usd: 0.2, mean_minutes: 4.1, cost_usd: 4 }, b: { tickets: 20, mean_measure: 2.6, mean_file_match: 0.61, mean_cost_usd: 0.2, mean_minutes: 2.6, cost_usd: 4 } },
    },
  })

  it('says B was better with its own unit, draws the range and names the measure in the table', () => {
    render(<VerdictResult e={e} r={e.result!} />)
    expect(screen.getByTestId('verdict-reason')).toHaveTextContent('High effort was better: 1.5 minutes lower on average')
    expect(screen.getByTestId('range-figure')).toHaveTextContent('B is 1.5 minutes lower on average, which is better.')
    expect(screen.getByTestId('range-scale')).toBeInTheDocument()
    const table = screen.getByTestId('side-table')
    const row = within(table).getByRole('row', { name: /Planning time, average/ })
    expect(row).toHaveTextContent('4.1 minutes')
    expect(row).toHaveTextContent('2.6 minutes')
    expect(within(table).getByRole('row', { name: /File match, average/ })).toBeInTheDocument()
    expect(screen.getByTestId('verdict-limit')).toHaveTextContent('Time says nothing about the plan.')
  })

  it('a Trial of file match has no extra row and keeps its words', () => {
    const plain = labEnded('clear', { id: 8 })
    render(<VerdictResult e={plain} r={plain.result!} />)
    expect(screen.getByTestId('verdict-reason')).toHaveTextContent('High effort named the right files more often: 9.5 points better on average')
    expect(within(screen.getByTestId('side-table')).queryByRole('row', { name: /Planning time/ })).toBeNull()
  })
})

describe('the file match next to a verdict about cost (#1461)', () => {
  const cost = { id: 'cost_usd', name: 'Cost', unit: 'USD', direction: 'lower' } as const
  const base = labEnded('clear', { id: 9 })

  it('always shows the file match of both sides, with a sentence when the cheaper side was worse', () => {
    const e = labEnded('clear', { id: 9, measure: cost, result: { ...base.result!, file_match_check: { a: 0.61, b: 0.42, cheaper: 'b', text: 'The cheaper side (B) was worse at naming the right files.' } } })
    render(<VerdictResult e={e} r={e.result!} />)
    expect(screen.getByTestId('file-match-check')).toHaveTextContent('File match: A 61 %, B 42 %.')
    expect(screen.getByTestId('file-match-warning')).toHaveTextContent('The cheaper side (B) was worse at naming the right files. A cheap bad plan is no win.')
  })

  it('shows the numbers without a warning when the cheaper side was not worse', () => {
    const e = labEnded('clear', { id: 9, measure: cost, result: { ...base.result!, file_match_check: { a: 0.5, b: 0.6, cheaper: 'b', text: null } } })
    render(<VerdictResult e={e} r={e.result!} />)
    expect(screen.getByTestId('file-match-check')).toHaveTextContent('File match: A 50 %, B 60 %.')
    expect(screen.queryByTestId('file-match-warning')).toBeNull()
  })

  it('shows nothing for a measure that is file match', () => {
    render(<VerdictResult e={base} r={base.result!} />)
    expect(screen.queryByTestId('file-match-check')).toBeNull()
  })
})
