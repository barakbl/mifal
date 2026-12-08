import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { DesignAcceptance } from '@/lib/api/types'
import { renderWithProviders } from '@/features/runs/testUtils'
import { AcceptanceSection } from './AcceptanceSection'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { acceptAsIs: vi.fn(), runAcceptance: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const failed: DesignAcceptance = {
  status: 'fail', error: '', fix_ticket: 77, accepted_reason: '',
  flows: [{ id: 'f3', title: 'Triage list · row → Ticket detail', ok: false, why: 'not reached' }, { id: 'f4', title: 'Back', ok: true, why: '' }],
  findings: [{ severity: 'blocking', screen: 'Ticket detail', state: '', text: 'the Close button is missing' }],
}

beforeEach(() => vi.resetAllMocks())

describe('the design acceptance of an umbrella', () => {
  it('lists the broken flows and the blocking findings and names the fix ticket', () => {
    renderWithProviders(<AcceptanceSection number={10} acceptance={failed} />)
    expect(screen.getByTestId('acceptance-status')).toHaveTextContent('fix ticket #77')
    const list = screen.getByTestId('acceptance-problems')
    expect(list).toHaveTextContent('Triage list · row → Ticket detail')
    expect(list).toHaveTextContent('the Close button is missing')
    expect(list).not.toHaveTextContent('Back')
  })

  it('needs a reason to accept as is', async () => {
    m.acceptAsIs.mockResolvedValue({ ...failed, status: 'accepted' })
    renderWithProviders(<AcceptanceSection number={10} acceptance={failed} />)
    await userEvent.click(screen.getByRole('button', { name: 'Accept as is' }))
    const confirm = screen.getByRole('button', { name: 'Confirm: accept as is' })
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Reason for accepting as is'), 'out of scope')
    await userEvent.click(confirm)
    expect(m.acceptAsIs).toHaveBeenCalledWith(expect.any(String), 10, 'out of scope')
  })

  it('shows a running check without actions', () => {
    renderWithProviders(<AcceptanceSection number={10} acceptance={{ ...failed, status: 'running', flows: [], findings: [] }} />)
    expect(screen.getByTestId('acceptance-status')).toHaveTextContent('is running')
    expect(screen.queryByRole('button', { name: 'Accept as is' })).toBeNull()
  })
})
