import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { FollowUp } from '@/lib/api/types'
import FollowUpsPage from './FollowUpsPage'
import { VIEW_KEY } from './grouping'
import { featuresOn } from '@/test/features'
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }))
vi.mock('sonner', () => ({ toast }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), getFeatures: vi.fn(), listWorkflows: vi.fn(), listFollowUps: vi.fn(), closeFollowUp: vi.fn(),
      closeFollowUps: vi.fn(), ticketFromFollowUp: vi.fn(), ticketFromFollowUps: vi.fn(), checkFixedFollowUps: vi.fn(),
      followUpTriageSummary: vi.fn(), listTriagedFollowUps: vi.fn(), reopenFollowUp: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const store = new Map<string, string>()
const memoryStorage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) }

let n = 0
const item = (over: Partial<FollowUp> = {}): FollowUp => ({
  id: ++n, summary: `Summary ${n}`, detail: '', reviewer: 'Code review', run_ticket: '7', run_seq: 2, step_id: '05-code-review',
  status: 'pending', ticket_number: null, ticket_url: null, created_at: '2026-01-02T03:04:05Z',
  impact: null, effort: null, category: null, file: null, line: null, pr_number: null, workflow_id: null, ranked_by: null, group_ticket: null,
  ...over,
})
const board = (id: string, name: string) => ({ meta: { id, name, description: '', type: 'dev', created_at: '', active_version: 1 }, counts: {} })

function renderPage(search = '') {
  return renderApp(<FollowUpsPage />, { path: `/r/widgets/follow-ups${search}`, route: '/r/:repo/follow-ups' })
}
const mobile = () => {
  window.matchMedia = ((q: string) => ({ matches: true, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} })) as unknown as typeof window.matchMedia
}
const deferred = <T,>() => {
  let resolve!: (v: T) => void
  const promise = new Promise<T>((r) => { resolve = r })
  return { promise, resolve }
}

describe('GroupedFollowUps (toggle on)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    store.clear()
    vi.stubGlobal('localStorage', memoryStorage)
    stubMatchMedia()
    n = 0
    m.followUpTriageSummary.mockResolvedValue({ duplicates_merged: 0, closed_removed: 0, closed_changed: 0, cleanup_tickets: 0, high_pending: 0 })
    m.listTriagedFollowUps.mockResolvedValue([])
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getFeatures.mockResolvedValue(featuresOn('mifal-156-followups-grouped'))
    m.listWorkflows.mockResolvedValue([board('default', 'Default'), board('alpha', 'Alpha')])
  })

  const seed = () => [
    item({ summary: 'Low in A', run_ticket: '1', ticket_title: 'Alpha work', impact: 'low', effort: 'S', category: 'naming', pr_url: 'https://github.com/o/r/pull/3' }),
    item({ summary: 'Medium in B', run_ticket: '2', run_seq: 1, ticket_title: 'Beta work', impact: 'medium', effort: 'M', category: 'tests' }),
    item({ summary: 'High in B', run_ticket: '2', run_seq: 4, impact: 'high', effort: 'S', category: 'tests', reviewer: 'Security review', ranked_by: 'backfill', detail: 'call it load_x', file: 'a.py', line: 3, file_url: 'https://github.com/o/r/blob/abc/a.py#L3' }),
  ]

  it('groups by ticket, best item first, with the header facts and runs inside', async () => {
    m.listFollowUps.mockResolvedValue(seed())
    renderPage()
    const groups = await screen.findAllByTestId('follow-up-group')
    expect(groups).toHaveLength(2)
    expect(within(groups[0]).getByTestId('group-title')).toHaveTextContent('#2 Beta work')
    expect(within(groups[0]).getByTestId('group-count')).toHaveTextContent('2 items')
    expect(within(groups[0]).getByTestId('group-impact')).toHaveTextContent('High impact')
    expect(within(groups[1]).getByTestId('group-pr')).toHaveAttribute('href', 'https://github.com/o/r/pull/3')
    const runs = within(groups[0]).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(runs).toEqual(['run 4', 'run 1'])
  })

  it('shows the item card facts: rank, effort, category, reviewer, file link, hint, run link', async () => {
    m.listFollowUps.mockResolvedValue(seed())
    renderPage()
    const card = (await screen.findByText('High in B')).closest('li')!
    expect(within(card).getByTestId('impact-badge')).toHaveAttribute('data-impact', 'high')
    expect(within(card).getByText('Effort S')).toBeInTheDocument()
    expect(within(card).getByText('tests')).toBeInTheDocument()
    expect(within(card).getByTestId('follow-up-reviewer')).toHaveTextContent('Security review')
    const file = within(card).getByTestId('follow-up-file')
    expect(file).toHaveAttribute('href', 'https://github.com/o/r/blob/abc/a.py#L3')
    expect(file).toHaveAttribute('rel', 'noopener noreferrer')
    expect(within(card).getByTestId('ranked-later')).toBeInTheDocument()
    expect(within(card).getByTestId('follow-up-run')).toHaveAttribute('href', '/r/widgets/runs/2/4')
    expect(within(card).getByTestId('follow-up-fix')).toHaveTextContent('call it load_x')
  })

  it('clamps a long fix to 3 lines until Show more', async () => {
    m.listFollowUps.mockResolvedValue([item({ detail: 'x '.repeat(150) })])
    renderPage()
    const fix = await screen.findByTestId('follow-up-fix')
    expect(fix.className).toContain('line-clamp-3')
    await userEvent.click(screen.getByRole('button', { name: 'Show more' }))
    expect(fix.className).not.toContain('line-clamp-3')
  })

  it('starts a large group with the first 3 items and expands on demand; a group collapses', async () => {
    m.listFollowUps.mockResolvedValue([1, 2, 3, 4, 5].map((i) => item({ run_ticket: '9', impact: 'high', effort: 'S', summary: `big ${i}` })))
    renderPage()
    expect(await screen.findAllByTestId('follow-up')).toHaveLength(3)
    await userEvent.click(screen.getByTestId('group-show-more'))
    expect(screen.getAllByTestId('follow-up')).toHaveLength(5)
    const head = screen.getByRole('button', { name: /#9/ })
    expect(head).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(head)
    expect(head).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryAllByTestId('follow-up')).toHaveLength(0)
  })

  it('switches to one ranked list that names each ticket, and remembers the choice', async () => {
    m.listFollowUps.mockResolvedValue(seed())
    const first = renderPage()
    await userEvent.click(await screen.findByTestId('view-ranked'))
    const cards = await screen.findAllByTestId('follow-up')
    expect(cards.map((c) => within(c).getByText(/^(Low|Medium|High) in/).textContent)).toEqual(['High in B', 'Medium in B', 'Low in A'])
    expect(within(cards[2]).getByTestId('follow-up-ticket')).toHaveTextContent('#1 Alpha work')
    expect(store.get(VIEW_KEY)).toBe('ranked')
    first.unmount()
    renderPage()  // a new visit opens in the remembered view
    expect(await screen.findByTestId('follow-ups-ranked')).toBeInTheDocument()
    expect(screen.queryByTestId('follow-up-group')).toBeNull()
  })

  it('writes the filters to the URL, counts options, and reads them back', async () => {
    m.listFollowUps.mockResolvedValue(seed())
    const { router } = renderPage()
    expect(await screen.findByTestId('filter-category-tests')).toHaveTextContent('2')
    await userEvent.click(screen.getByTestId('filter-impact-high'))
    await userEvent.click(screen.getByTestId('filter-impact-low'))
    await userEvent.click(screen.getByTestId('filter-category-tests'))
    expect(router.state.location.search).toBe('?impact=high&impact=low&category=tests')
    expect(screen.getAllByTestId('follow-up')).toHaveLength(1)
    expect(screen.getByTestId('follow-ups-count')).toHaveTextContent('1 of 3')
    await userEvent.click(screen.getByTestId('filter-impact-high'))
    await userEvent.click(screen.getByTestId('filter-impact-low'))
    await userEvent.click(screen.getByTestId('filter-reviewer-Security review'))
    await userEvent.click(screen.getByTestId('filter-category-tests'))
    await userEvent.click(screen.getByTestId('filter-reviewer-Security review'))
    expect(router.state.location.search).toBe('')
  })

  it('opens with the filters of the URL and offers Clear filters when nothing matches', async () => {
    m.listFollowUps.mockResolvedValue(seed())
    const { router } = renderPage('?impact=low&category=tests')
    expect(await screen.findByTestId('follow-ups-no-match')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(router.state.location.search).toBe('')
    expect(screen.getAllByTestId('follow-up-group')).toHaveLength(2)
  })

  it('creates a ticket on the board picked in the dialog', async () => {
    m.listFollowUps.mockResolvedValueOnce([item({ summary: 'One', workflow_id: 'alpha' })]).mockResolvedValue([])
    m.ticketFromFollowUp.mockResolvedValue({ number: 9, url: 'https://x/9', started: false, workflow: 'alpha' })
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: /create ticket/i }))
    const dialog = await screen.findByTestId('create-ticket-dialog')
    expect(await within(dialog).findByTestId('board-picker')).toHaveTextContent('Alpha')  // the item's own workflow
    await userEvent.click(within(dialog).getByTestId('board-picker'))
    await userEvent.click(await screen.findByRole('option', { name: 'Default' }))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create ticket' }))
    await waitFor(() => expect(m.ticketFromFollowUp).toHaveBeenCalledWith('widgets', 1, { workflow: 'default' }))
    expect(await screen.findByTestId('follow-ups-empty')).toBeInTheDocument()
  })

  it('shows a note, not an error, when the list refresh fails after the ticket was created', async () => {
    m.listFollowUps.mockResolvedValueOnce([item({ summary: 'One', workflow_id: 'alpha' })]).mockRejectedValue(new Error('offline'))
    m.ticketFromFollowUp.mockResolvedValue({ number: 9, url: 'https://x/9', started: false, workflow: 'alpha' })
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: /create ticket/i }))
    const dialog = await screen.findByTestId('create-ticket-dialog')
    await within(dialog).findByTestId('board-picker')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create ticket' }))
    await waitFor(() => expect(toast.warning).toHaveBeenCalledWith('List not refreshed', expect.anything()))
    await waitFor(() => expect(screen.queryByTestId('create-ticket-dialog')).toBeNull())  // closed as a success
    expect(screen.queryByTestId('dialog-error')).toBeNull()
    expect(toast.error).not.toHaveBeenCalled()
    expect(m.ticketFromFollowUp).toHaveBeenCalledTimes(1)
    const [, opts] = toast.warning.mock.calls[0]
    expect(opts.description).toMatch(/ticket was created/)  // names the action that went through
    expect(opts.action.label).toBe('Refresh')
    const calls = m.listFollowUps.mock.calls.length
    opts.action.onClick()
    await waitFor(() => expect(m.listFollowUps.mock.calls.length).toBeGreaterThan(calls))
  })

  it('closes one item', async () => {
    m.listFollowUps.mockResolvedValueOnce([item({ summary: 'One' })]).mockResolvedValue([])
    m.closeFollowUp.mockResolvedValue({})
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: 'Close: One' }))
    await waitFor(() => expect(m.closeFollowUp).toHaveBeenCalledWith('widgets', 1))
    expect(await screen.findByTestId('follow-ups-empty')).toBeInTheDocument()
  })

  it('selects a group and closes the selection in one call', async () => {
    m.listFollowUps.mockResolvedValueOnce(seed()).mockResolvedValue([])
    m.closeFollowUps.mockResolvedValue([])
    renderPage()
    await userEvent.click(await screen.findByLabelText(/Select all in #2 Beta work/))
    expect(screen.getByTestId('bulk-count')).toHaveTextContent('2 selected')
    await userEvent.click(screen.getByRole('button', { name: /Close selected/ }))
    expect(m.closeFollowUps).not.toHaveBeenCalled()  // several items: asks first
    const dialog = await screen.findByTestId('confirm-close-dialog')
    expect(dialog).toHaveTextContent('Close 2 items?')
    await userEvent.click(within(dialog).getByTestId('confirm-close'))
    await waitFor(() => expect(m.closeFollowUps).toHaveBeenCalledWith('widgets', [2, 3]))
    await waitFor(() => expect(screen.queryByTestId('bulk-bar')).toBeNull())
  })

  it('does not close anything when the confirmation is cancelled', async () => {
    m.listFollowUps.mockResolvedValue(seed())
    renderPage()
    await userEvent.click(await screen.findByLabelText(/Select all in #2 Beta work/))
    await userEvent.click(screen.getByRole('button', { name: /Close selected/ }))
    await userEvent.click(within(await screen.findByTestId('confirm-close-dialog')).getByRole('button', { name: 'Cancel' }))
    expect(m.closeFollowUps).not.toHaveBeenCalled()
    expect(screen.getByTestId('bulk-count')).toHaveTextContent('2 selected')
  })

  it('selects only the visible items of a large group, and opens a collapsed group first', async () => {
    m.listFollowUps.mockResolvedValue([1, 2, 3, 4, 5].map((i) => item({ run_ticket: '9', impact: 'high', effort: 'S', summary: `big ${i}` })))
    renderPage()
    const head = await screen.findByRole('button', { name: /#9/ })
    await userEvent.click(head)  // collapse
    await userEvent.click(screen.getByLabelText(/Select all in Ticket #9/))
    expect(head).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getAllByTestId('follow-up')).toHaveLength(3)
    expect(screen.getByTestId('bulk-count')).toHaveTextContent('3 selected')  // not the 2 hidden ones
    expect(screen.getByLabelText(/Select all in Ticket #9/)).toBeChecked()
  })

  it('asks the server for the file links, which the flat list does not', async () => {
    m.listFollowUps.mockResolvedValue(seed())
    renderPage()
    await screen.findAllByTestId('follow-up-group')
    expect(m.listFollowUps).toHaveBeenCalledWith('widgets', {}, true)
  })

  it('drafts one ticket from several selected items and links them all', async () => {
    m.listFollowUps.mockResolvedValueOnce(seed()).mockResolvedValue([])
    m.ticketFromFollowUps.mockResolvedValue({ number: 12, url: 'https://x/12', started: false, workflow: 'default' })
    renderPage()
    await userEvent.click(await screen.findByLabelText('Select: High in B'))
    await userEvent.click(screen.getByLabelText('Select: Medium in B'))
    await userEvent.click(screen.getByRole('button', { name: /One ticket/ }))
    const dialog = await screen.findByTestId('merge-ticket-dialog')
    const title = within(dialog).getByTestId('merge-title') as HTMLInputElement
    expect(title.value).toBe('High in B (and 1 more)')
    expect((within(dialog).getByTestId('merge-body') as HTMLTextAreaElement).value).toContain('Fix: call it load_x')
    await userEvent.clear(title)
    await userEvent.type(title, 'Tidy B')
    await within(dialog).findByTestId('board-picker')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create ticket' }))
    await waitFor(() => expect(m.ticketFromFollowUps).toHaveBeenCalledTimes(1))
    const [repo, body] = m.ticketFromFollowUps.mock.calls[0]
    expect(repo).toBe('widgets')
    expect(body).toMatchObject({ ids: [2, 3], title: 'Tidy B', workflow: 'default' })
    expect(body.body).toContain('Medium in B')
  })

  it('keeps the draft and the dialog open when creating the ticket fails', async () => {
    m.listFollowUps.mockResolvedValue(seed())
    m.ticketFromFollowUps.mockRejectedValueOnce(new Error('GitHub is down')).mockResolvedValue({ number: 12, url: '', started: false, workflow: 'default' })
    renderPage()
    await userEvent.click(await screen.findByLabelText('Select: High in B'))
    await userEvent.click(screen.getByLabelText('Select: Medium in B'))
    await userEvent.click(screen.getByRole('button', { name: /One ticket/ }))
    const dialog = await screen.findByTestId('merge-ticket-dialog')
    const title = within(dialog).getByTestId('merge-title') as HTMLInputElement
    await userEvent.clear(title)
    await userEvent.type(title, 'My edit')
    await within(dialog).findByTestId('board-picker')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create ticket' }))
    expect(await within(dialog).findByTestId('dialog-error')).toHaveTextContent('GitHub is down')
    expect((within(dialog).getByTestId('merge-title') as HTMLInputElement).value).toBe('My edit')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create ticket' }))  // retry with the same draft
    await waitFor(() => expect(m.ticketFromFollowUps).toHaveBeenCalledTimes(2))
    expect(m.ticketFromFollowUps.mock.calls[1][1]).toMatchObject({ title: 'My edit' })
    await waitFor(() => expect(screen.queryByTestId('merge-ticket-dialog')).toBeNull())
  })

  it('closes the already-fixed items the server flags, after a confirmation', async () => {
    m.listFollowUps.mockResolvedValueOnce(seed()).mockResolvedValue([])
    m.checkFixedFollowUps.mockResolvedValue([{ id: 1, reason: 'a.py no longer exists on main' }, { id: 3, reason: 'b.py has 2 lines on main' }])
    m.closeFollowUps.mockResolvedValue([])
    renderPage()
    await userEvent.click(await screen.findByTestId('check-fixed'))
    await waitFor(() => expect(m.checkFixedFollowUps).toHaveBeenCalledWith('widgets', expect.arrayContaining([1, 2, 3])))
    const dialog = await screen.findByTestId('fixed-dialog')
    expect(within(dialog).getByText('a.py no longer exists on main')).toBeInTheDocument()
    await userEvent.click(within(dialog).getAllByRole('checkbox')[1])  // keep the second one
    await userEvent.click(within(dialog).getByRole('button', { name: 'Close 1' }))
    await waitFor(() => expect(m.closeFollowUps).toHaveBeenCalledWith('widgets', [1]))
  })

  it('says so when nothing looks fixed', async () => {
    m.listFollowUps.mockResolvedValue(seed())
    m.checkFixedFollowUps.mockResolvedValue([])
    renderPage()
    await userEvent.click(await screen.findByTestId('check-fixed'))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('None of the 3 items')))
    expect(screen.queryByTestId('fixed-dialog')).toBeNull()
  })

  it('locks only the item it works on, not the page', async () => {
    const slow = deferred<unknown>()
    m.listFollowUps.mockResolvedValue([item({ summary: 'First' }), item({ summary: 'Second' })])
    m.closeFollowUp.mockReturnValueOnce(slow.promise).mockResolvedValue({})
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: 'Close: First' }))
    expect(screen.getByRole('button', { name: 'Close: First' })).toBeDisabled()
    expect(screen.getByLabelText('Select: First')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Close: Second' })).toBeEnabled()
    await userEvent.click(screen.getByRole('button', { name: 'Close: Second' }))  // a second action runs meanwhile
    await waitFor(() => expect(m.closeFollowUp).toHaveBeenCalledTimes(2))
    await act(async () => { slow.resolve({}) })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Close: First' })).toBeEnabled())
  })

  it('keeps the page usable and says why when an action fails', async () => {
    m.listFollowUps.mockResolvedValue([item({ summary: 'One' })])
    m.closeFollowUp.mockRejectedValue(new Error('boom'))
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: 'Close: One' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not close it', { description: 'boom' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Close: One' })).toBeEnabled())
  })

  it('puts the filters in a sheet on mobile', async () => {
    mobile()
    m.listFollowUps.mockResolvedValue(seed())
    const { router } = renderPage()
    expect(await screen.findByTestId('filters-open')).toBeInTheDocument()
    expect(screen.queryByTestId('filter-bar')).toBeNull()
    await userEvent.click(screen.getByTestId('filters-open'))
    const sheet = await screen.findByTestId('filter-sheet')
    await userEvent.click(within(sheet).getByTestId('filter-impact-high'))
    expect(router.state.location.search).toBe('?impact=high')
    await userEvent.click(within(sheet).getByRole('button', { name: 'Done' }))
    await waitFor(() => expect(screen.getByTestId('filters-open')).toHaveTextContent('Filters (1)'))
  })

  it('renders 300 items without drawing them all', async () => {
    const many = Array.from({ length: 300 }, (_, i) => item({ run_ticket: String(100 + (i % 60)), impact: 'low', summary: `bulk ${i}` }))
    m.listFollowUps.mockResolvedValue(many)
    renderPage()
    await screen.findAllByTestId('follow-up-group')
    expect(screen.getAllByTestId('follow-up-group').length).toBeLessThanOrEqual(15)
    expect(screen.getAllByTestId('follow-up').length).toBeLessThanOrEqual(15 * 3)
    await userEvent.click(screen.getByTestId('view-ranked'))
    expect(await screen.findAllByTestId('follow-up')).toHaveLength(50)
    await userEvent.click(screen.getByTestId('ranked-show-more'))
    expect(screen.getAllByTestId('follow-up')).toHaveLength(100)
  })

  describe('triage strip', () => {
    const summary = { duplicates_merged: 0, closed_removed: 0, closed_changed: 0, cleanup_tickets: 0, high_pending: 3 }
    beforeEach(() => {
      m.followUpTriageSummary.mockResolvedValue(summary)
      m.listTriagedFollowUps.mockResolvedValue([])
    })

    it('the high-impact badge is a button that filters to high impact', async () => {
      m.listFollowUps.mockResolvedValue([item({ impact: 'high' }), item({ impact: 'low' })])
      renderPage()
      await userEvent.click(await screen.findByTestId('high-pending'))
      expect(screen.getByTestId('filter-impact-high')).toHaveAttribute('aria-pressed', 'true')
      expect(screen.getAllByTestId('follow-up')).toHaveLength(1)
    })

    it('hides the badge in the Closed by triage view and shows the count on the button', async () => {
      m.listFollowUps.mockResolvedValue([item()])
      m.listTriagedFollowUps.mockResolvedValue([{ ...item(), status: 'closed', closed_reason: 'file removed' }])
      renderPage('?triaged=1')
      expect(await screen.findByTestId('triaged-count')).toHaveTextContent('1')
      expect(screen.queryByTestId('high-pending')).toBeNull()
    })

    it('the empty text says how to get back, and the button leaves the view', async () => {
      m.listFollowUps.mockResolvedValue([item()])
      renderPage('?triaged=1')
      const empty = await screen.findByTestId('triaged-empty')
      expect(empty).toHaveTextContent('Turn off "Closed by triage"')
      await userEvent.click(within(empty).getByRole('button', { name: 'Show pending' }))
      expect(await screen.findAllByTestId('follow-up')).toHaveLength(1)
    })

    it('a triaged row shows the closed date and links to the PR and the run; reopening says where it went', async () => {
      m.listFollowUps.mockResolvedValue([item()])
      m.listTriagedFollowUps.mockResolvedValue([{ ...item({ pr_number: 12, pr_url: 'https://github.com/o/r/pull/12', ticket_title: 'Add login' }), status: 'closed', closed_reason: 'file removed', closed_at: '2026-03-04T05:06:07Z' }])
      m.reopenFollowUp.mockResolvedValue(item())
      renderPage('?triaged=1')
      expect(await screen.findByTestId('closed-at')).toHaveTextContent(/Closed .*2026/)
      expect(screen.getByTestId('triaged-source')).toHaveAttribute('href', 'https://github.com/o/r/pull/12')
      expect(screen.getByTestId('triaged-run')).toHaveAttribute('href', '/r/widgets/runs/7/2')
      await userEvent.click(screen.getByRole('button', { name: /reopen/i }))
      await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Reopened. It is back in the pending list'))
    })
  })
})
