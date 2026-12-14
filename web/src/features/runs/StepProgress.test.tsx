import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { buildRun, buildSteps, at, T0 } from './fixtures'
import { StepProgress } from './StepProgress'
import { Timeline } from './Timeline'
import type { StepProgressData } from '@/lib/api/types'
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

const counts = (over: Partial<StepProgressData> = {}): StepProgressData => ({
  state: 'running', ahead: null, phase: 'server tests', total: 2314, done: 812, failed: 1, current: 'tests/test_engine_run.py::test_x',
  failures: ['tests/test_a.py::test_one'], updated_at: at(1), has_counts: true, running_since: at(0), last_move_at: at(0), ...over,
})

describe('StepProgress with live counts', () => {
  it('shows tests done and failed, the phase, the time beside it and the first failed names', () => {
    render(<StepProgress startedAt={at(-600)} now={T0 + 240_000} estimateMs={540_000} progress={counts()} />)
    const bar = screen.getByRole('progressbar')
    expect(bar).toHaveAccessibleName('Run tests progress')
    expect(bar).toHaveAttribute('aria-valuenow', '812')
    expect(bar).toHaveAttribute('aria-valuemax', '2314')
    expect(bar).toHaveAttribute('aria-valuetext', '812 of 2,314, 1 failed')
    expect(screen.getByText('812 / 2,314 · 1 failed')).toBeInTheDocument()
    expect(screen.getByText('server tests')).toBeInTheDocument()
    expect(screen.getByText('4m of about 9m')).toBeInTheDocument() // counted from the slot, not from the step start
    expect(screen.getByTestId('progress-failures')).toHaveTextContent('tests/test_a.py::test_one')
    expect(screen.queryByTestId('progress-stalled')).toBeNull()
  })

  it('without a total the bar is indeterminate and says how many are done', () => {
    render(<StepProgress startedAt={at(0)} now={T0 + 10_000} estimateMs={null} progress={counts({ total: null, failed: 0, failures: [] })} />)
    expect(screen.getByRole('progressbar')).not.toHaveAttribute('aria-valuenow')
    expect(screen.getByText('812 done')).toBeInTheDocument()
  })

  it('says it waits for a check slot, with the number ahead, instead of an empty bar', () => {
    const waiting = counts({ state: 'waiting', ahead: 2, has_counts: false, running_since: null })
    render(<StepProgress startedAt={at(0)} now={T0 + 90_000} estimateMs={60_000} progress={waiting} />)
    expect(screen.getByText('Waiting for a check slot · 2 ahead')).toBeInTheDocument()
    expect(screen.queryByText(/longer than usual/)).toBeNull()
  })

  it('keeps the time bar without counts, counted from the slot', () => {
    const none = counts({ has_counts: false, total: null, done: 0, failed: 0, failures: [], current: null, phase: null, running_since: at(60) })
    render(<StepProgress startedAt={at(0)} now={T0 + 90_000} estimateMs={60_000} progress={none} />)
    expect(screen.getByText('~50%')).toBeInTheDocument()
  })

  it('names the first failed test under the bar in the compact variant', () => {
    render(<StepProgress compact startedAt={at(0)} now={T0 + 10_000} estimateMs={null} progress={counts({ failed: 3, failures: ['tests/test_a.py::test_one', 'tests/test_b.py::test_two', 'tests/test_c.py::test_three'] })} />)
    const el = screen.getByTestId('progress-failures-compact')
    expect(el).toHaveTextContent('tests/test_a.py::test_one')
    expect(el).toHaveTextContent('+2 more')
    expect(el).toHaveAttribute('role', 'status')
  })

  it('announces the stall hint and the failure list', () => {
    render(<StepProgress startedAt={at(0)} now={T0 + 12 * 60_000} estimateMs={null} progress={counts({ last_move_at: at(60) })} />)
    expect(screen.getByTestId('progress-stalled')).toHaveAttribute('role', 'status')
    expect(screen.getByTestId('progress-failures').parentElement).toHaveAttribute('role', 'status')
  })

  it('shows an amber hint when no test finished for 10 minutes, only as a hint', () => {
    render(<StepProgress startedAt={at(0)} now={T0 + 12 * 60_000} estimateMs={null} progress={counts({ last_move_at: at(60) })} />)
    expect(screen.getByTestId('progress-stalled')).toHaveTextContent('Stalled: no test finished for 11 min')
    expect(screen.getByTestId('progress-stalled')).toHaveClass('text-status-warn-text')
  })

  it('compact: one line with the counts', () => {
    render(<StepProgress compact startedAt={at(0)} now={T0} estimateMs={null} progress={counts()} />)
    expect(screen.getByText('812 / 2,314 · 1 failed')).toBeInTheDocument()
    expect(screen.queryByTestId('progress-failures')).toBeNull()
  })
})

describe('StepProgress compact without counts (#801)', () => {
  const none = counts({ has_counts: false, total: null, done: 0, failed: 0, failures: [], phase: null, current: null })
  it('shows the elapsed time', () => {
    render(<StepProgress compact label="Tests" startedAt={at(0)} now={T0 + 192_000} estimateMs={null} progress={none} />)
    expect(screen.getByText('Tests · 3m 12s')).toBeInTheDocument()
  })
  it('adds the usual time when there is one', () => {
    render(<StepProgress compact label="Tests" startedAt={at(0)} now={T0 + 192_000} estimateMs={300_000} progress={none} />)
    expect(screen.getByText('Tests · 3m 12s of ~5m')).toBeInTheDocument()
  })
  it('keeps the waiting line', () => {
    render(<StepProgress compact label="Tests" startedAt={at(0)} now={T0} estimateMs={null} progress={{ ...none, state: 'waiting', ahead: 2 }} />)
    expect(screen.getByText('Waiting for a check slot · 2 ahead')).toBeInTheDocument()
  })
})

describe('Timeline with live counts', () => {
  it('uses the counts of the run detail and shows none once the step finished', () => {
    const props = { expanded: new Set<string>(), onToggle: () => {} }
    const base = runningTests('test')
    const id = base.record.steps[base.record.steps.length - 1].id
    renderWithProviders(<Timeline detail={{ ...base, step_progress: { [id]: counts() } }} {...props} />)
    expect(screen.getByText('812 / 2,314 · 1 failed')).toBeInTheDocument()
    const done = runningTests('test', 'succeeded')
    renderWithProviders(<Timeline detail={{ ...done, step_progress: { [done.record.steps[done.record.steps.length - 1].id]: counts() } }} {...props} />)
    expect(screen.getAllByText('812 / 2,314 · 1 failed')).toHaveLength(1)
  })
})

describe('Timeline, a step that waits for the baseline', () => {
  it('shows the baseline wait instead of the time bar', () => {
    const detail = runningTests('test')
    const last = detail.record.steps[detail.record.steps.length - 1]
    last.waiting_on = { kind: 'baseline', sha: '48263c5abcdef', since: at(0), done: 412, total: 1180 }
    renderWithProviders(<Timeline detail={detail} expanded={new Set<string>()} onToggle={() => {}} />)
    expect(screen.getByTestId('baseline-wait')).toHaveTextContent('412 of 1,180 tests')
    expect(screen.queryByText('Progress unknown')).not.toBeInTheDocument()
  })
})
