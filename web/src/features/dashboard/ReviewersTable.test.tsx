import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { makeDashboard } from './fixtures'
import { ReviewersTable } from './ReviewersTable'

const reviewers = makeDashboard().breakdowns.reviewers

describe('ReviewersTable', () => {
  it('shows the numbers of each reviewer', () => {
    render(<ReviewersTable reviewers={reviewers} />)
    const rows = screen.getAllByTestId('reviewer-row')
    expect(rows).toHaveLength(2)
    const code = within(rows[0])
    expect(rows[0]).toHaveTextContent('Code review')
    expect(code.getByTestId('reviewer-sessions')).toHaveTextContent('10')
    expect(code.getByTestId('reviewer-cost')).toHaveTextContent('$4.00')
    expect(code.getByTestId('reviewer-findings')).toHaveTextContent('3 / 2 / 5')
    expect(code.getByTestId('reviewer-accepted')).toHaveTextContent('4 of 10')
    expect(code.getByTestId('reviewer-resolution')).toHaveTextContent('40%')
    expect(code.getByTestId('reviewer-cost-per')).toHaveTextContent('$1.00')
    expect(code.getByTestId('reviewer-changes')).toHaveTextContent('30%')
  })

  it('says "none accepted" instead of a cost when nothing was accepted', () => {
    render(<ReviewersTable reviewers={reviewers} />)
    const docs = within(screen.getAllByTestId('reviewer-row')[1])
    expect(docs.getByTestId('reviewer-cost-per')).toHaveTextContent('none accepted')
    expect(docs.getByTestId('reviewer-resolution')).toHaveTextContent('0%')
  })

  it('shows a dash for a rate with nothing to divide', () => {
    render(<ReviewersTable reviewers={[{ ...reviewers[1], raised: 0, resolution_rate: null, rounds: 0, changes_share: null }]} />)
    const row = within(screen.getByTestId('reviewer-row'))
    expect(row.getByTestId('reviewer-resolution')).toHaveTextContent('–')
    expect(row.getByTestId('reviewer-changes')).toHaveTextContent('–')
  })

  it('scrolls sideways on a phone with the reviewer name fixed', () => {
    render(<ReviewersTable reviewers={reviewers} />)
    expect(screen.getByTestId('reviewers-scroll').className).toContain('overflow-x-auto')
    expect(screen.getByRole('columnheader', { name: 'Reviewer' }).className).toContain('sticky')
    expect(within(screen.getAllByTestId('reviewer-row')[0]).getByRole('rowheader').className).toContain('sticky')
  })

  it('has an empty state', () => {
    render(<ReviewersTable reviewers={[]} />)
    expect(screen.getByTestId('reviewers-empty')).toBeInTheDocument()
  })

  it('the sideways scroll area is a named, focusable region and the table has a caption', () => {
    render(<ReviewersTable reviewers={reviewers} />)
    const region = screen.getByRole('region', { name: /reviewers table/i })
    expect(region).toHaveAttribute('tabindex', '0')
    expect(screen.getByRole('table')).toHaveAccessibleName(/cost and accepted findings/i)
  })
})
