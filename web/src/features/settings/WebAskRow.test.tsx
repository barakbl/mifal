import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { toRepoForm } from './forms'
import { WebAskRow } from './rows'
import type { RepoSettings } from '@/lib/api/types'

const values = toRepoForm({ limits: {} } as RepoSettings)

describe('WebAskRow', () => {
  it('has the ask switch, the hold minutes and the built-in switch, and sets them', async () => {
    const set = vi.fn()
    render(<WebAskRow values={values} set={set} errors={{}} added={[]} />)
    expect(screen.getByTestId('settings-web-ask')).toBeChecked()
    expect(screen.getByTestId('settings-web-hold')).toHaveValue(10)
    expect(screen.getByTestId('settings-web-builtin')).toBeChecked()
    expect(screen.queryByTestId('web-added')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('settings-web-ask'))
    expect(set).toHaveBeenCalledWith('web_ask', 'off')
    await userEvent.click(screen.getByTestId('settings-web-builtin'))
    expect(set).toHaveBeenCalledWith('web_builtin', 'off')
  })

  it('lists the hosts added through approvals with the ticket', () => {
    render(<WebAskRow values={{ ...values, web_ask: 'off' }} set={vi.fn()} errors={{}} added={[{ host: '*.hot.net.il', at: '2026-12-13T10:00:00+00:00', ticket: '713' }]} />)
    const row = within(screen.getByTestId('web-added-host'))
    expect(row.getByText('*.hot.net.il')).toBeInTheDocument()
    expect(screen.getByTestId('web-added-host')).toHaveTextContent('from #713')
    expect(screen.getByTestId('settings-web-hold')).toBeDisabled() // asking is off: the hold does not apply
  })

  it('shows the hold error', () => {
    render(<WebAskRow values={{ ...values, web_hold: '0' }} set={vi.fn()} errors={{ web_hold: 'Use a whole number of minutes from 1 to 120.' }} added={[]} />)
    expect(screen.getByText(/1 to 120/)).toBeInTheDocument()
  })
})
