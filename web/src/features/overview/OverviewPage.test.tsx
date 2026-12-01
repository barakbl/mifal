import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useAddRepoDialog } from '@/features/repos/AddRepoDialog'
import { useRelocateRepoDialog } from '@/features/repos/RelocateRepoDialog'
import { makeAttention, makeItem } from '@/features/inbox/fixtures'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { RunSummary } from '@/lib/api/types'
import OverviewPage from './OverviewPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn(), listRepos: vi.fn(), removeRepo: vi.fn(), pauseRuntime: vi.fn(), cancelIssue: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const live: RunSummary = {
  ticket: '12', seq: 1, kind: 'issue', status: 'running', workflow_id: 'default', workflow_version: 1,
  issue: { number: 12, title: 'Paginate the table', url: '' }, created_at: '2026-11-19T10:00:00Z',
  started_at: new Date(Date.now() - 125_000).toISOString(), finished_at: null, duration_ms: null, cost_usd: 0,
  error: null, pr: null, current: ['Coder'],
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.getAttention.mockResolvedValue(makeAttention([]))
  useAddRepoDialog.setState({ isOpen: false })
  useRelocateRepoDialog.setState({ repoId: null })
})

describe('OverviewPage inbox section', () => {
  it('shows the first five rows and a See all link with the total', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo()]))
    const items = Array.from({ length: 7 }, (_, i) => makeItem({ id: `i${i}`, title: `Task ${i}`, since: `2026-12-01T0${i}:00:00Z` }))
    m.getAttention.mockResolvedValue(makeAttention(items))
    renderApp(<OverviewPage />)
    const section = await screen.findByTestId('inbox-section')
    expect(within(section).getAllByTestId('inbox-row')).toHaveLength(5)
    expect(within(section).getAllByTestId('inbox-title')[0]).toHaveTextContent('Task 0')
    expect(within(section).getByTestId('inbox-see-all')).toHaveTextContent('See all (7)')
    expect(within(section).getByTestId('inbox-see-all')).toHaveAttribute('href', '/inbox')
  })

  it('shows nothing when nothing needs you', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo()]))
    renderApp(<OverviewPage />)
    await screen.findByTestId('repo-grid')
    await waitFor(() => expect(m.getAttention).toHaveBeenCalled())
    expect(screen.queryByTestId('inbox-section')).toBeNull()
  })
})

describe('OverviewPage cards: what needs you', () => {
  it('says "Needs you: N" with the kinds, keeps Merging apart, and links the brain count', async () => {
    m.listRepos.mockResolvedValue(makeList([
      makeRepo({ counts: { backlog: 0, ready: 0, running: 0, failed: 0, in_review: 5, needs_review: 2, merging: 2, merge_failed: 1, review: 0, done: 0 }, knowledge_pending: 3 }),
    ]))
    m.getAttention.mockResolvedValue(makeAttention([
      makeItem({ id: 'a', kind: 'merge_failed' }), makeItem({ id: 'b' }), makeItem({ id: 'c' }),
      makeItem({ id: 'z', repo: 'other', kind: 'question' }),
    ]))
    renderApp(<OverviewPage />)
    const card = within(await screen.findByTestId('repo-card'))
    await waitFor(() => expect(card.getByTestId('repo-needs-you')).toHaveTextContent('Needs you: 3'))
    expect(card.getByTestId('repo-needs-you-kinds')).toHaveTextContent('1 merge failed · 2 need review')
    expect(card.getByTestId('stat-merging')).toHaveTextContent('2')
    expect(card.getByTestId('repo-needs-you')).not.toHaveTextContent('Merging')
    expect(card.getByTestId('repo-brain')).toHaveTextContent('Brain: 3 waiting')
    expect(card.getByTestId('repo-brain')).toHaveAttribute('href', '/r/widgets/knowledge')
  })

  it('shows no chip when nothing waits', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo()]))
    renderApp(<OverviewPage />)
    const card = within(await screen.findByTestId('repo-card'))
    expect(card.getByTestId('stat-needs-review')).toHaveTextContent('0')
    expect(card.queryByTestId('repo-needs-you')).toBeNull()
    expect(card.queryByTestId('repo-brain')).toBeNull()
  })
})

describe('OverviewPage', () => {
  it('renders a card per repo with counts, live runs and the summary strip', async () => {
    m.listRepos.mockResolvedValue(makeList([
      makeRepo({ counts: { backlog: 4, ready: 2, running: 1, failed: 3, in_review: 5, needs_review: 2, merging: 2, merge_failed: 1, review: 2, done: 9 }, live: [live] }),
      makeRepo({ id: 'blog', name: 'Blog', github: null, path: '/Users/me/dev/blog', position: 1 }),
    ], { running_total: 1, max_concurrent_total: 5 }))
    renderApp(<OverviewPage />)
    const cards = await screen.findAllByTestId('repo-card')
    expect(cards).toHaveLength(2)
    const first = within(cards[0])
    expect(first.getByText('Widgets').closest('a')).toHaveAttribute('href', '/r/widgets')
    expect(first.getByTestId('repo-github')).toHaveTextContent('acme/widgets')
    expect(first.getByTestId('repo-path')).toHaveTextContent('~/dev/widgets')
    expect(first.getByTestId('stat-failed')).toHaveTextContent('3')
    expect(first.queryByTestId('stat-in-review')).toBeNull()
    expect(first.getByTestId('stat-needs-review')).toHaveTextContent('2')
    expect(first.getByTestId('stat-merging')).toHaveTextContent('2')
    expect(first.getByTestId('stat-merge-failed')).toHaveTextContent('1')
    expect(first.getByTestId('engine-pill')).toHaveTextContent('Running')
    const run = first.getByTestId('live-run')
    expect(run).toHaveTextContent('#12')
    expect(run).toHaveTextContent('Paginate the table')
    expect(run).toHaveAttribute('href', '/r/widgets/runs/12/1')
    const second = within(cards[1])
    expect(second.getByText('No GitHub remote')).toBeInTheDocument()
    expect(second.queryByTestId('repo-needs-you')).toBeNull()
    expect(second.queryByTestId('repo-brain')).toBeNull()
    expect(second.getByTestId('connect-github')).toHaveAttribute('href', '/r/blog/settings')
    expect(screen.getByTestId('summary-running')).toHaveTextContent('1 of 5')
    expect(screen.getByTestId('summary-repos')).toHaveTextContent('2')
  })

  it('greys out a missing repo and offers Relocate and Remove', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo({ state: 'missing', runtime: null, state_detail: 'Folder not found' })]))
    renderApp(<OverviewPage />)
    const card = await screen.findByTestId('repo-card')
    expect(within(card).getByTestId('missing-badge')).toHaveTextContent('Missing')
    expect(within(card).queryByRole('link', { name: 'Widgets' })).toBeNull()
    await userEvent.click(within(card).getByTestId('relocate-btn'))
    expect(useRelocateRepoDialog.getState().repoId).toBe('widgets')
    await userEvent.click(within(card).getByTestId('remove-btn'))
    expect(await screen.findByTestId('remove-repo-dialog')).toHaveTextContent('Remove Widgets')
  })

  it('opens the add dialog from the add card', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo()]))
    renderApp(<OverviewPage />)
    await userEvent.click(await screen.findByTestId('add-repo-card'))
    expect(useAddRepoDialog.getState().isOpen).toBe(true)
  })

  it('shows a welcoming hero when there are no repos', async () => {
    m.listRepos.mockResolvedValue(makeList([]))
    renderApp(<OverviewPage />)
    expect(await screen.findByRole('heading', { name: 'Add your first repo' })).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('hero-add-repo'))
    expect(useAddRepoDialog.getState().isOpen).toBe(true)
  })

  it('shows an error state with retry', async () => {
    m.listRepos.mockRejectedValueOnce(new Error('boom'))
    renderApp(<OverviewPage />)
    expect(await screen.findByTestId('overview-error')).toHaveTextContent('boom')
    m.listRepos.mockResolvedValue(makeList([makeRepo()]))
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('repo-card')).toBeInTheDocument()
  })
})
