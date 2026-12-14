import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { item } from './fixtures'
import { TicketPicker } from './TicketPicker'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listWorkflows: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const wf = (id: string, name: string) => ({ meta: { id, name, active_version: 1 } })

function renderPicker() {
  return renderApp(
    <TicketPicker repo="widgets" item={item('a')} open onOpenChange={() => {}} pending={false} error={null} onConfirm={() => {}} />,
    { path: '/r/widgets/dailies/7', route: '/r/:repo/dailies/:id' },
  )
}

describe('TicketPicker', () => {
  beforeEach(() => {
    stubMatchMedia()
    vi.resetAllMocks()
  })

  it('disables Create ticket when the boards fail, and Retry loads them again', async () => {
    m.listWorkflows.mockRejectedValueOnce(new Error('down')).mockResolvedValue([wf('bugs', 'Bugs')])
    renderPicker()
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Could not load the boards.')
    expect(within(dialog).getByRole('button', { name: 'Create ticket' })).toBeDisabled()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Create ticket' })).toBeEnabled())
    expect(await within(dialog).findByTestId('daily-board')).toHaveTextContent('Bugs')
  })

  it('keeps status text out of the label and points the label at the select', async () => {
    m.listWorkflows.mockResolvedValue([wf('bugs', 'Bugs')])
    renderPicker()
    const board = await screen.findByTestId('daily-board')
    expect(screen.getByText('Board').tagName).toBe('LABEL')
    expect(screen.getByText('Board')).toHaveAttribute('for', board.id)
    expect(screen.getByText('Board').querySelector('p')).toBeNull()
  })
})
