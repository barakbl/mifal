import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { FollowUp } from '@/lib/api/types'
import FollowUpsPage from './FollowUpsPage'
import { featuresOn } from '@/test/features'
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn(), listFollowUps: vi.fn(), followUpTriageSummary: vi.fn(), listTriagedFollowUps: vi.fn(), reopenFollowUp: vi.fn(), closeFollowUp: vi.fn(), ticketFromFollowUp: vi.fn() } }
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

const store = new Map<string, string>()
const memoryStorage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) }

describe('FollowUpsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    store.clear()
    vi.stubGlobal('localStorage', memoryStorage)
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getFeatures.mockResolvedValue(featuresOn())  // the toggle is off: the flat list
    m.followUpTriageSummary.mockResolvedValue({ duplicates_merged: 0, closed_removed: 0, closed_changed: 0, cleanup_tickets: 0, high_pending: 0 })
  })

  it('lists pending items with a link to the run', async () => {
    m.listFollowUps.mockResolvedValue([item(1, 'Rename the helper'), item(2, 'Add a test')])
    renderPage()
    expect(await screen.findAllByTestId('follow-up')).toHaveLength(2)
    expect(screen.getByText('Rename the helper')).toBeInTheDocument()
    expect(screen.getAllByTestId('follow-up-run')[0]).toHaveAttribute('href', '/r/widgets/runs/7/2')
  })

  it('has "Save as idea" on every card', async () => {
    m.listFollowUps.mockResolvedValue([item(1, 'Fix A'), item(2, 'Fix B')])
    renderPage()
    expect(await screen.findAllByTestId('follow-up')).toHaveLength(2)
    expect(screen.getAllByTestId('save-as-idea')).toHaveLength(2)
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

  it('says grouped Follow-ups is available while the toggle is off, and the notice can be dismissed for good', async () => {
    m.listFollowUps.mockResolvedValue([item(1, 'Rename the helper')])
    const first = renderPage()
    const notice = await screen.findByTestId('feature-notice')
    expect(notice).toHaveTextContent('Grouped Follow-ups is available')
    expect(screen.getByTestId('feature-notice-link')).toHaveAttribute('href', '/toggles#mifal-156-followups-grouped')
    await userEvent.click(screen.getByTestId('feature-notice-dismiss'))
    expect(screen.queryByTestId('feature-notice')).toBeNull()
    expect(store.get('mifal:notice-dismissed:mifal-156-followups-grouped')).toBe('1')
    first.unmount()
    renderPage()
    await screen.findAllByTestId('follow-up')
    expect(screen.queryByTestId('feature-notice')).toBeNull()
  })

  it('has no notice once the toggle is on', async () => {
    m.getFeatures.mockResolvedValue(featuresOn('mifal-156-followups-grouped'))
    m.listFollowUps.mockResolvedValue([])
    renderPage()
    await waitFor(() => expect(m.getFeatures).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByTestId('feature-notice')).toBeNull()
  })

  describe('triage', () => {
    it('shows the last 7 days and the high-impact badge', async () => {
      m.listFollowUps.mockResolvedValue([item(1, 'Rename the helper')])
      m.followUpTriageSummary.mockResolvedValue({ duplicates_merged: 12, closed_removed: 0, closed_changed: 31, cleanup_tickets: 1, high_pending: 3 })
      renderPage()
      expect(await screen.findByTestId('triage-summary')).toHaveTextContent('12 duplicates merged · 31 closed: code changed · 1 cleanup ticket')
      expect(screen.getByTestId('high-pending')).toHaveTextContent('3 high-impact pending')
    })

    it('hides the summary and the badge when triage did nothing', async () => {
      m.listFollowUps.mockResolvedValue([item(1, 'Rename the helper')])
      renderPage()
      await screen.findByTestId('triage-strip')
      await waitFor(() => expect(m.followUpTriageSummary).toHaveBeenCalled())
      expect(screen.queryByTestId('triage-summary')).toBeNull()
      expect(screen.queryByTestId('high-pending')).toBeNull()
    })

    it('lists what triage closed with the reason and reopens one', async () => {
      m.listFollowUps.mockResolvedValue([item(1, 'Rename the helper')])
      let reopened = false  // the strip's count also reads the list, so the answer follows the reopen, not the call order
      m.listTriagedFollowUps.mockImplementation(async () => (reopened ? [] : [{ ...item(5, 'Old finding'), status: 'closed', closed_reason: 'file removed', seen: 2 }]))
      m.reopenFollowUp.mockImplementation(async () => { reopened = true; return item(5, 'Old finding') })
      renderPage()
      await userEvent.click(await screen.findByTestId('filter-triaged'))
      expect(await screen.findByTestId('closed-reason')).toHaveTextContent('file removed')
      expect(screen.getByText('Old finding')).toBeInTheDocument()
      await userEvent.click(screen.getByRole('button', { name: /reopen/i }))
      await waitFor(() => expect(m.reopenFollowUp).toHaveBeenCalledWith('widgets', 5))
      expect(await screen.findByTestId('triaged-empty')).toBeInTheDocument()
      await userEvent.click(screen.getByTestId('filter-triaged'))
      expect(await screen.findAllByTestId('follow-up')).toHaveLength(1)
    })
  })
})
