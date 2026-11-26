import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { RunDetails, runHref } from './RunDrawer'
import { makeLane, makeRun } from './fixtures'

describe('RunDetails', () => {
  const failed = makeRun({
    seq: 2, status: 'failed', error_reason: 'retries_exhausted', waited_ms: 120_000, cost_usd: 2.5, billing: 'subscription',
    pr: { number: 7, url: 'https://github.com/a/b/pull/7', state: 'merged', merged_at: '2026-03-01T00:00:00Z' },
  })
  const lane = makeLane({ runs: [makeRun({ seq: 1 }), failed] })

  it('shows status, kind, failure, PR state, waited time, cost and the steps', () => {
    render(<MemoryRouter><RunDetails lane={lane} run={failed} now={Date.now()} onSelectRun={() => {}} /></MemoryRouter>)
    const body = screen.getByTestId('run-drawer-body')
    expect(within(body).getByText('Failed')).toBeInTheDocument()
    expect(within(body).getAllByText('Issue')[0]).toBeInTheDocument()
    expect(screen.getByTestId('drawer-error')).toHaveTextContent('retries_exhausted')
    expect(screen.getByTestId('drawer-pr')).toHaveAttribute('href', 'https://github.com/a/b/pull/7')
    expect(screen.getByTestId('drawer-pr-state')).toHaveTextContent('Merged')
    expect(body).toHaveTextContent('Waited for you')
    expect(body).toHaveTextContent('2m00s')
    expect(body).toHaveTextContent('$2.50')
    expect(body).toHaveTextContent('subscription')
    expect(within(screen.getByTestId('drawer-steps')).getAllByRole('listitem')).toHaveLength(2)
    expect(within(screen.getByTestId('drawer-steps')).getByText('planner')).toBeInTheDocument()
  })

  it('lists the other runs of the ticket and selects one on click', async () => {
    const onSelect = vi.fn()
    render(<MemoryRouter><RunDetails lane={lane} run={failed} now={Date.now()} onSelectRun={onSelect} /></MemoryRouter>)
    const others = within(screen.getByTestId('drawer-others'))
    expect(others.getAllByRole('button')).toHaveLength(1)
    await userEvent.click(others.getByRole('button', { name: /run 1/i }))
    expect(onSelect).toHaveBeenCalledWith(1)
  })

  it('builds the run page link from the lane (explore lane → ticket "explore")', () => {
    expect(runHref(lane, 2)).toBe('/r/widgets/runs/12/2')
    expect(runHref(makeLane({ key: 'widgets:explore', explore: true, issue_number: null }), 1)).toBe('/r/widgets/runs/explore/1')
  })
})
