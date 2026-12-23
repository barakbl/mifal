import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { CheckRunResult, StepRecord } from '@/lib/api/types'
import { NetFrozenChip, NetStepInfo } from './NetStepInfo'

const step = (extra: Partial<StepRecord>) => ({ id: '06-net', status: 'succeeded', summary: '2 scenarios passed', check_kind: 'net', ...extra }) as StepRecord
const result = (details: object, status: 'pass' | 'fail' = 'pass') => ({ status, summary: '', details, exit_code: null, duration_ms: 0, error: null }) as CheckRunResult

describe('NetStepInfo (#693)', () => {
  it('a passed check lists the scenarios it ran', () => {
    render(<NetStepInfo step={step({})} result={result({ affected: ['a.spec.ts', 'b.spec.ts'] })} />)
    expect(screen.getByTestId('net-passed').textContent).toContain('Passed')
    expect(screen.getByTestId('net-affected').querySelectorAll('li')).toHaveLength(2)
  })

  it('a broken scenario and a new surface go back to the Coder', () => {
    const { rerender } = render(<NetStepInfo step={step({ status: 'failed' })} result={result({ affected: ['a.spec.ts'], broken: ['a.spec.ts'] }, 'fail')} />)
    expect(screen.getByTestId('net-broken').textContent).toContain('back to the Coder')
    expect(screen.queryByTestId('net-passed')).toBeNull()
    rerender(<NetStepInfo step={step({ status: 'failed' })} result={result({ new_surfaces: ['http_route:/x'] }, 'fail')} />)
    expect(screen.getByTestId('net-new-surface-list').textContent).toContain('http_route:/x')
  })

  it('a noted behavior change shows its reason for the reviewers', () => {
    render(<NetStepInfo step={step({})} result={result({ affected: ['a.spec.ts'], behavior_changes: [{ scenario: 'a.spec.ts', reason: 'sorted by name' }] })} />)
    expect(screen.getByTestId('net-behavior-change').textContent).toContain('for the reviewers')
    expect(screen.getByTestId('net-behavior-change-item').textContent).toContain('sorted by name')
  })

  it('a frozen net violation is named', () => {
    render(<NetStepInfo step={step({ status: 'failed' })} result={result({ frozen_violations: ['e2e/net/a.spec.ts'] }, 'fail')} />)
    expect(screen.getByTestId('net-frozen-files').textContent).toContain('e2e/net/a.spec.ts')
  })

  it('net first stopped without a net says why instead of building', () => {
    render(<MemoryRouter><NetStepInfo step={step({ check_kind: 'net_first', status: 'failed', summary: 'the plan names no files' })} result={result({ state: 'blocked' }, 'fail')} /></MemoryRouter>)
    expect(screen.getByTestId('net-first-blocked').textContent).toContain('the plan names no files')
    expect(screen.queryByTestId('net-first-building')).toBeNull()
  })

  it('a failed check with no detail lists shows the summary', () => {
    render(<NetStepInfo step={step({ status: 'failed', summary: 'harness crashed' })} result={result({}, 'fail')} />)
    expect(screen.getByTestId('net-failed').textContent).toContain('harness crashed')
  })

  it('net first shows building, then ready and frozen', () => {
    const building = <NetStepInfo step={step({ check_kind: 'net_first', status: 'failed', summary: 'Building the area net (#7)' })} result={result({ state: 'building', net: 7 }, 'fail')} />
    const { rerender } = render(<MemoryRouter initialEntries={['/r/my%20repo%3F/runs/1/1']}><Routes><Route path="/r/:repo/*" element={building} /></Routes></MemoryRouter>)
    expect(screen.getByTestId('net-first-building').textContent).toContain('Building the area net')
    expect(screen.getByTestId('net-first-building').textContent).toContain('Answer the Planner questions')
    expect(screen.getByTestId('net-first-link').getAttribute('href')).toBe('/r/my%20repo%3F/net/7')
    rerender(<MemoryRouter><NetStepInfo step={step({ check_kind: 'net_first' })} result={result({ state: 'ready', net: 7, files: ['src/a.py'] })} /></MemoryRouter>)
    expect(screen.getByTestId('net-first-ready').textContent).toContain('Net ready · Coder started · net frozen')
    expect(screen.getByTestId('net-first-files').textContent).toContain('src/a.py')
  })

  it('shows nothing for a skipped step or one with no result; the chip says the net is frozen', () => {
    const { container, rerender } = render(<NetStepInfo step={step({ status: 'skipped' })} result={result({})} />)
    expect(container).toBeEmptyDOMElement()
    rerender(<NetStepInfo step={step({})} result={null} />)
    expect(container).toBeEmptyDOMElement()
    rerender(<NetFrozenChip />)
    expect(screen.getByTestId('net-frozen-chip').textContent).toContain('Net frozen')
  })
})
