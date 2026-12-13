import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { StepRecord } from '@/lib/api/types'
import { CheckStepInfo, ReusedTests } from './CheckInfo'

const step = (extra: Partial<StepRecord>) =>
  ({ id: '06-run-tests', status: 'skipped', summary: 'Ran 0 of 2 selected', ...extra }) as StepRecord

describe('ReusedTests (#395)', () => {
  it('lists the files the Coder already passed with their session and tree', () => {
    const reused = [
      { file: 'server/tests/test_a.py', session: 2, tree: 'abcdef1234567890' },
      { file: 'server/tests/test_b.py', session: 2, tree: 'abcdef1234567890' },
    ]
    render(<CheckStepInfo step={step({ reused_tests: reused })} base="main" />)
    const box = screen.getByTestId('reused-tests')
    expect(box.textContent).toContain('abcdef1')
    expect(box.textContent).toContain('server/tests/test_a.py')
    expect(box.textContent).toContain('(session 2)')
  })

  it('renders nothing for a step that reused nothing', () => {
    const { container } = render(<ReusedTests step={step({ reused_tests: [] })} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('CI step block', () => {
  const ci = (extra: Partial<StepRecord>) => step({ check_kind: 'ci', check_source: 'generic', status: 'failed', ...extra })

  it('shows the head sha and a link to the checks, no source chip, and the Environment badge', () => {
    render(<CheckStepInfo base="main" prUrl="https://github.com/o/r/pull/9" step={ci({ ci_heads: ['0000000aaaa', 'abcdef1234567'], failure_category: 'environment' })} />)
    expect(screen.getByTestId('ci-head')).toHaveTextContent('abcdef1')
    expect(screen.getByTestId('ci-link')).toHaveAttribute('href', 'https://github.com/o/r/pull/9/checks')
    expect(screen.getByTestId('failure-category')).toHaveTextContent('Environment')
    expect(screen.queryByTestId('check-source')).toBeNull()
  })

  it('says whether the re-run turned the run green', () => {
    const { unmount } = render(<CheckStepInfo base="main" step={ci({ ci_reran: true, outcome: 'pass' })} />)
    expect(screen.getByTestId('ci-reran')).toHaveTextContent('Re-ran the failed jobs, then passed')
    unmount()
    render(<CheckStepInfo base="main" step={ci({ ci_reran: true, outcome: 'fail' })} />)
    expect(screen.getByTestId('ci-reran')).toHaveTextContent('still failing')
  })
})

describe('long test lists', () => {
  const ids = Array.from({ length: 25 }, (_, i) => `tests/test_x.py::test_${i}`)

  it('caps the failures at 10 and opens the rest on request', async () => {
    render(<CheckStepInfo base="main" step={step({ new_failed_tests: ids })} />)
    const box = screen.getByTestId('new-failures')
    expect(within(box).getAllByRole('listitem')).toHaveLength(10)
    const btn = within(box).getByRole('button', { name: 'Show all 25 failures' })
    expect(btn).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(btn)
    expect(within(box).getAllByRole('listitem')).toHaveLength(25)
    expect(within(box).getByRole('button')).toHaveAttribute('aria-expanded', 'true')
  })

  it('writes the reused heading without a second parenthesis and collapses long lists', () => {
    const reused = Array.from({ length: 12 }, (_, i) => ({ file: `t${i}.py`, session: 1, tree: 'abcdef1234567890' }))
    render(<CheckStepInfo base="main" step={step({ reused_tests: reused })} />)
    const box = screen.getByTestId('reused-tests')
    expect(box).toHaveTextContent("Already passed in the Coder's run on this code (abcdef1): 12 files")
    expect(within(box).getAllByRole('listitem')).toHaveLength(10)
  })
})
