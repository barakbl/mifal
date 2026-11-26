import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { buildRun, buildSteps, at, T0 } from './fixtures'
import { StepProgress } from './StepProgress'
import { Timeline } from './Timeline'
import { renderWithProviders } from './testUtils'

const started = at(0)

describe('StepProgress', () => {
  it('shows elapsed vs estimate as a percentage', () => {
    render(<StepProgress startedAt={started} now={T0 + 30_000} estimateMs={60_000} />)
    const bar = screen.getByRole('progressbar')
    expect(bar).toHaveAttribute('aria-valuenow', '50')
    expect(screen.getByText('~50%')).toBeInTheDocument()
  })

  it('caps at 95% and says "longer than usual" past the estimate', () => {
    render(<StepProgress startedAt={started} now={T0 + 120_000} estimateMs={60_000} />)
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '95')
    expect(screen.getByText('longer than usual')).toBeInTheDocument()
  })

  it('falls back to an indeterminate bar without an estimate', () => {
    render(<StepProgress startedAt={started} now={T0 + 30_000} estimateMs={null} />)
    expect(screen.getByRole('progressbar')).not.toHaveAttribute('aria-valuenow')
    expect(screen.getByText('Progress unknown')).toBeInTheDocument()
  })
})

function runningTests(kind: 'test' | 'lint' | null, status: 'running' | 'succeeded' = 'running') {
  const steps = buildSteps()
  const last = steps[steps.length - 1]
  steps[steps.length - 1] = {
    ...last, node_id: 'tests', node_type: 'check', node_name: 'Run tests', check_kind: kind, role: null, agent: null, status,
    finished_at: status === 'running' ? null : at(400), duration_ms: status === 'running' ? null : 37_000,
  }
  return buildRun({}, steps)
}

describe('Timeline progress bar', () => {
  const props = { expanded: new Set<string>(), onToggle: () => {} }

  it('shows the bar next to the time for a running test check', () => {
    const detail = { ...runningTests('test'), step_estimates: { tests: 60_000 } }
    renderWithProviders(<Timeline detail={detail} {...props} />)
    expect(screen.getAllByRole('progressbar')).toHaveLength(1)
    expect(screen.getByTestId('timeline').textContent).toMatch(/\d+s/)
  })

  it('shows "Progress unknown" when the server sent no estimate', () => {
    renderWithProviders(<Timeline detail={runningTests('test')} {...props} />)
    expect(screen.getByText('Progress unknown')).toBeInTheDocument()
  })

  it('shows no bar for other checks, agents or finished test checks', () => {
    renderWithProviders(<Timeline detail={runningTests('lint')} {...props} />)
    expect(screen.queryByRole('progressbar')).toBeNull()
  })

  it('shows no bar once the test check finished', () => {
    renderWithProviders(<Timeline detail={runningTests('test', 'succeeded')} {...props} />)
    expect(screen.queryByRole('progressbar')).toBeNull()
  })
})
