// #732: the role switches say On / Off in words, like the switch rows next to them.
import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { WebAccessRow } from './rows'

describe('WebAccessRow', () => {
  it('shows On or Off beside each role switch', () => {
    render(<WebAccessRow values={{ web_domains: '', web_planner: 'on', web_coder: 'off' }} set={() => {}} errors={{}} />)
    const planner = screen.getByTestId('settings-web-planner').closest('label')!
    const coder = screen.getByTestId('settings-web-coder').closest('label')!
    expect(within(planner).getByText('On')).toBeInTheDocument()
    expect(within(coder).getByText('Off')).toBeInTheDocument()
  })
})
