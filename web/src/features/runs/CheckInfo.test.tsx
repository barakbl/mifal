import { render, screen } from '@testing-library/react'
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
