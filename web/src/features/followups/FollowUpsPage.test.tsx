import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { FollowUp } from '@/lib/api/types'
import FollowUpsPage from './FollowUpsPage'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getGlobalSettings: vi.fn(), listFollowUps: vi.fn(), closeFollowUp: vi.fn(), ticketFromFollowUp: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const item = (id: number, summary: string): FollowUp => ({
  id, summary, detail: 'Where: a.py:3', reviewer: 'Code review', run_ticket: '7', run_seq: 2, step_id: '05-code-review',
  status: 'pending', ticket_number: null, ticket_url: null, created_at: '2026-01-02T03:04:05Z',
  impact: null, effort: null, category: null, file: null, line: null, pr_number: null, workflow_id: null, ranked_by: null, group_ticket: null,
})

function renderPage() {
  return renderApp(<FollowUpsPage />, { path: '/r/widgets/follow-ups', route: '/r/:repo/follow-ups' })
}

describe('FollowUpsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getGlobalSettings.mockResolvedValue({ followups_grouped: false })  // the toggle is off: the flat list
  })

  it('lists pending items with a link to the run', async () => {
    m.listFollowUps.mockResolvedValue([item(1, 'Rename the helper'), item(2, 'Add a test')])
    renderPage()
    expect(await screen.findAllByTestId('follow-up')).toHaveLength(2)
    expect(screen.getByText('Rename the helper')).toBeInTheDocument()
    expect(screen.getAllByTestId('follow-up-run')[0]).toHaveAttribute('href', '/r/widgets/runs/7/2')
  })

  it('creates a ticket and the item leaves the list', async () => {
    m.listFollowUps.mockResolvedValueOnce([item(1, 'Rename the helper')]).mockResolvedValue([])
    m.ticketFromFollowUp.mockResolvedValue({ number: 9, url: 'https://x/9', started: false, workflow: null })
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: /create ticket/i }))
    await waitFor(() => expect(m.ticketFromFollowUp).toHaveBeenCalledWith('widgets', 1))
    expect(await screen.findByTestId('follow-ups-empty')).toBeInTheDocument()
  })

  it('closes an item without a ticket', async () => {
    m.listFollowUps.mockResolvedValueOnce([item(1, 'Rename the helper')]).mockResolvedValue([])
    m.closeFollowUp.mockResolvedValue({ ...item(1, 'x'), status: 'closed' })
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: /close without a ticket/i }))
    await waitFor(() => expect(m.closeFollowUp).toHaveBeenCalledWith('widgets', 1))
    expect(m.ticketFromFollowUp).not.toHaveBeenCalled()
    expect(await screen.findByTestId('follow-ups-empty')).toBeInTheDocument()
  })

  it('shows the error state', async () => {
    m.listFollowUps.mockRejectedValue(new Error('server down'))
    renderPage()
    expect(await screen.findByTestId('settings-error')).toHaveTextContent('server down')
  })
})
