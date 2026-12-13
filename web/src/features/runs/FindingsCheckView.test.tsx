import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { FindingsCheckGroup } from '@/lib/api/types'
import { FindingsCheckView } from './FindingsCheckView'
import { renderWithProviders } from './testUtils'

const group = (id: number, status: 'confirmed' | 'not_confirmed' | 'unclear', reason: string): FindingsCheckGroup => ({
  id, severity: 'blocking', summary: `finding ${id}`, file: 'a.py', line: 3, reviewers: ['Code review', 'Security review'],
  check: { status, reason, looked_at: ['a.py'] },
})

describe('FindingsCheckView', () => {
  it('labels each finding, lists its reviewers and shows the reason of a finding that is not confirmed', () => {
    renderWithProviders(<FindingsCheckView report={{ error: null, findings: [group(1, 'confirmed', 'The code has it'), group(2, 'not_confirmed', 'The guard exists'), group(3, 'unclear', '')] }} />)
    const items = screen.getAllByTestId('findings-check-item')
    expect(items.map((i) => within(i).getByTestId('findings-check-status').textContent)).toEqual(['Confirmed', 'Not confirmed', 'Unclear'])
    expect(within(items[0]).getByTestId('findings-check-reviewers')).toHaveTextContent('Code review, Security review')
    expect(within(items[1]).getByTestId('findings-check-reason')).toHaveTextContent('Not confirmed: The guard exists')
    expect(within(items[2]).queryByTestId('findings-check-reason')).not.toBeInTheDocument()
  })
  it('falls back when a finding is not confirmed without a reason, and explains the Confirmed chip', () => {
    renderWithProviders(<FindingsCheckView report={{ error: null, findings: [group(1, 'not_confirmed', ''), group(2, 'confirmed', 'ok')] }} />)
    const items = screen.getAllByTestId('findings-check-item')
    expect(within(items[0]).getByTestId('findings-check-reason')).toHaveTextContent('Not confirmed: No reason given.')
    const chip = within(items[1]).getByTestId('findings-check-status')
    expect(chip.closest('[data-hint]')).toHaveAttribute('aria-describedby')
    expect(document.body).toHaveTextContent('reviewer was right')
    expect(chip).not.toHaveClass('text-status-fail-text')
  })
  it('says there is nothing to show instead of an empty panel', () => {
    renderWithProviders(<FindingsCheckView report={{ error: null, findings: [] }} />)
    expect(screen.getByTestId('findings-check-empty')).toBeInTheDocument()
  })
  it('says so when the check step failed', () => {
    renderWithProviders(<FindingsCheckView report={{ error: 'timed out', findings: [] }} />)
    expect(screen.getByText(/The check did not finish \(timed out\)/)).toBeInTheDocument()
  })
})
