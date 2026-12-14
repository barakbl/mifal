import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { Autonomy } from '@/lib/api/types'
import { AutonomyChip } from './AutonomyChip'
import { AutonomyDefaultControl } from './AutonomyDefaultControl'
import { AutonomyPicker } from './AutonomyPicker'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: { listRepos: vi.fn(), getAutonomy: vi.fn(), setAutonomy: vi.fn(), getIssueAutonomy: vi.fn(), setIssueAutonomy: vi.fn(), getWorkflowBoard: vi.fn() },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
})

function Harness({ initial = 3, suggested = null, reason = '' }: { initial?: Autonomy; suggested?: Autonomy | null; reason?: string }) {
  const [v, setV] = useState<Autonomy>(initial)
  return <AutonomyPicker value={v} onChange={setV} suggested={suggested} reason={reason} />
}

describe('AutonomyPicker', () => {
  it('has the three levels, marks the selected one and moves with the arrow keys', async () => {
    renderApp(<Harness />)
    const radios = screen.getAllByRole('radio')
    expect(radios.map((r) => r.textContent)).toEqual(['3Decide for me', '2Ask when it matters', '1Ask me everything'])
    expect(screen.getByTestId('autonomy-3')).toHaveAttribute('aria-checked', 'true')
    screen.getByTestId('autonomy-3').focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByTestId('autonomy-2')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('autonomy-2')).toHaveFocus() // focus follows the selection
    await userEvent.click(screen.getByTestId('autonomy-1'))
    expect(screen.getByTestId('autonomy-1')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('autonomy-3')).toHaveAttribute('aria-checked', 'false')
  })

  it("shows Haiku's suggestion and its reason while the suggested level is selected", async () => {
    renderApp(<Harness initial={2} suggested={2} reason="The ticket is vague." />)
    expect(screen.getByTestId('autonomy-suggested')).toBeInTheDocument()
    expect(screen.getByTestId('autonomy-reason')).toHaveTextContent('The ticket is vague.')
    await userEvent.click(screen.getByTestId('autonomy-3'))
    expect(screen.queryByTestId('autonomy-reason')).not.toBeInTheDocument()
  })
})

describe('AutonomyDefaultControl (board settings)', () => {
  it("reads the board's default and saves a change", async () => {
    m.getAutonomy.mockResolvedValue({ level: 2 })
    m.setAutonomy.mockResolvedValue({ level: 1 })
    m.getWorkflowBoard.mockResolvedValue({})
    renderApp(<AutonomyDefaultControl workflow="dev" />, { path: '/r/widgets', route: '/r/:repo' })
    const trigger = await screen.findByTestId('autonomy-default')
    await waitFor(() => expect(trigger).toHaveTextContent('Ask when it matters'))
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: /Ask me everything/ }))
    await waitFor(() => expect(m.setAutonomy).toHaveBeenCalledWith('widgets', 'dev', 1))
  })
})

describe('AutonomyChip (ticket and run page)', () => {
  it('shows the level, says a change applies from the next planning step, and can go back to the board default', async () => {
    m.getIssueAutonomy.mockResolvedValue({ level: 3, effective: 3 })
    m.setIssueAutonomy.mockResolvedValue({ level: 1, effective: 1 })
    renderApp(<AutonomyChip number={7} />, { path: '/r/widgets', route: '/r/:repo' })
    const chip = await screen.findByTestId('autonomy-chip')
    expect(chip).toHaveTextContent('Autonomy: Decide for me')
    expect(screen.queryByTestId('autonomy-chip-default')).not.toBeInTheDocument()
    await userEvent.click(chip)
    expect(await screen.findByTestId('autonomy-applies')).toHaveTextContent('Applies from the next planning step.')
    await userEvent.click(screen.getByTestId('issue-autonomy-1'))
    await waitFor(() => expect(m.setIssueAutonomy).toHaveBeenCalledWith('widgets', 7, 1))
    await userEvent.click(await screen.findByTestId('autonomy-use-default'))
    await waitFor(() => expect(m.setIssueAutonomy).toHaveBeenLastCalledWith('widgets', 7, null))
  })

  it('says "board default" when the ticket has no level of its own', async () => {
    m.getIssueAutonomy.mockResolvedValue({ level: null, effective: 2 })
    renderApp(<AutonomyChip number={7} />, { path: '/r/widgets', route: '/r/:repo' })
    expect(await screen.findByTestId('autonomy-chip')).toHaveTextContent('Autonomy: Ask when it matters')
    expect(screen.getByTestId('autonomy-chip-default')).toHaveTextContent('board default')
  })
})
