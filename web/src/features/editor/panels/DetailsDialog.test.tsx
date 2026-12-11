import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { stubMatchMedia } from '@/features/repos/testUtils'
import { DetailsDialog } from './DetailsDialog'

const usePersistence = vi.fn()
vi.mock('../persistence', () => ({ usePersistence: () => usePersistence() }))
vi.mock('../lib/queries', () => ({ useWorkflowTypes: () => ({ data: [{ id: 'dev', name: 'Dev', icon: 'code' }] }) }))
vi.mock('@/lib/workflow-style', () => ({ WorkflowTypeIcon: () => null }))

const saveMeta = vi.fn()
const setDetailsOpen = vi.fn()
const persistence = (backlog?: 'labeled' | 'all') => ({
  id: 'default', detailsOpen: true, setDetailsOpen, saveMeta,
  meta: { name: 'Default', description: 'Does things', type: 'dev', ...(backlog ? { backlog } : {}) },
})

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  saveMeta.mockResolvedValue({ ok: true })
})

describe('DetailsDialog backlog', () => {
  it('shows labeled when the workflow has no value, and explains both options', async () => {
    usePersistence.mockReturnValue(persistence())
    render(<DetailsDialog />)
    expect(await screen.findByTestId('details-backlog')).toHaveTextContent('Only claimed tickets')
    expect(screen.getByTestId('details-backlog-help')).toHaveTextContent('Also open unclaimed issues')
    expect(screen.getByTestId('details-save')).toBeDisabled()
  })

  it('shows the saved value and sends only the changed backlog', async () => {
    usePersistence.mockReturnValue(persistence('all'))
    render(<DetailsDialog />)
    const trigger = await screen.findByTestId('details-backlog')
    expect(trigger).toHaveTextContent('Also open unclaimed issues')
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'Only claimed tickets' }))
    await userEvent.click(screen.getByTestId('details-save'))
    await waitFor(() => expect(saveMeta).toHaveBeenCalledWith({ backlog: 'labeled' }))
  })
})
