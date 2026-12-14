import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ManagerAutoWarning, riskyAutoActions } from './ManagerAutoWarning'

describe('ManagerAutoWarning', () => {
  it('warns when close_issue, cancel_run or change_setting is auto, and names them', () => {
    render(<ManagerAutoWarning levels={{ close_issue: 'auto', cancel_run: 'suggest', change_setting: 'auto', resume: 'auto' }} />)
    const warning = screen.getByTestId('manager-auto-warning')
    expect(warning).toHaveTextContent('close_issue, change_setting')
    expect(warning).not.toHaveTextContent('cancel_run')
    expect(warning).not.toHaveTextContent('resume')
  })

  it('does not overstate Undo', () => {
    render(<ManagerAutoWarning levels={{ close_issue: 'auto' }} />)
    const text = screen.getByTestId('manager-auto-warning').textContent ?? ''
    expect(text).toContain('only the most recent automatic action, for 24 hours')
    expect(text).toContain('does not restore a closed issue’s local run history')
  })

  it('is silent for the defaults and for the safe actions', () => {
    const { container, rerender } = render(<ManagerAutoWarning levels={undefined} />)
    expect(container).toBeEmptyDOMElement()
    rerender(<ManagerAutoWarning levels={{ resume: 'auto', park: 'off', close_issue: 'suggest' }} />)
    expect(container).toBeEmptyDOMElement()
    expect(riskyAutoActions({})).toEqual([])
  })
})
