import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { itemsOfEveryKind, makeAttention, makeItem } from './fixtures'
import InboxPage from './InboxPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn(), setReviewed: vi.fn(), runMerge: vi.fn(), retryIssue: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
})

const open = (qs = '') => renderApp(<InboxPage />, { path: `/inbox${qs}`, route: '/inbox' })
const rowOf = (kind: string) => screen.getAllByTestId('inbox-row').find((r) => r.getAttribute('data-kind') === kind)!

describe('InboxPage rows', () => {
  it('lists every kind in order with repo, number, title, summary, kind and the wait', async () => {
    m.getAttention.mockResolvedValue(makeAttention(itemsOfEveryKind()))
    open()
    const rows = await screen.findAllByTestId('inbox-row')
    expect(rows.map((r) => r.getAttribute('data-kind'))).toEqual(['question', 'environment', 'merge_failed', 'run_failed', 'needs_review', 'brain', 'prod', 'setup'])
    const review = within(rowOf('needs_review'))
    expect(review.getByTestId('inbox-repo')).toHaveTextContent('Widgets')
    expect(review.getByTestId('inbox-number')).toHaveTextContent('#5')
    expect(review.getByTestId('inbox-title')).toHaveTextContent('Review')
    expect(review.getByTestId('inbox-summary')).toHaveTextContent('The PR is ready for your review.')
    expect(review.getByTestId('inbox-kind')).toHaveTextContent('Needs review')
    expect(review.getByTestId('inbox-waiting')).toHaveTextContent(/^waiting /)
    // no start time: no wait label, and no number for a brain item
    expect(within(rowOf('brain')).queryByTestId('inbox-waiting')).toBeNull()
    expect(within(rowOf('brain')).queryByTestId('inbox-number')).toBeNull()
    expect(screen.getByTestId('inbox-count')).toHaveTextContent('8 things need you')
  })

  it('has the right action on each row: buttons for the one-click ones, links for the rest', async () => {
    m.getAttention.mockResolvedValue(makeAttention(itemsOfEveryKind()))
    open()
    await screen.findAllByTestId('inbox-row')
    const act = (k: string) => within(rowOf(k)).getByTestId('inbox-action')
    expect(act('question')).toHaveTextContent('Answer')
    expect(act('question')).toHaveAttribute('href', '/r/widgets/runs/T-1/1')
    expect(act('environment')).toHaveTextContent('Fix environment')
    expect(act('merge_failed').tagName).toBe('BUTTON')
    expect(act('merge_failed')).toHaveTextContent('Retry merge')
    expect(act('run_failed').tagName).toBe('BUTTON')
    expect(act('run_failed')).toHaveTextContent('Retry run')
    expect(act('needs_review').tagName).toBe('BUTTON')
    expect(act('needs_review')).toHaveTextContent('Mark reviewed')
    expect(act('brain')).toHaveTextContent('Review changes')
    expect(act('brain')).toHaveAttribute('href', '/r/widgets/knowledge')
    expect(act('prod')).toHaveTextContent('Open settings')
    expect(act('setup')).toHaveTextContent('Open settings')
    expect(act('setup')).toHaveAttribute('href', '/r/widgets/settings')
  })

  it('a production item that links to a run says "Open run"', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'p', kind: 'prod', action: 'fix_deploy', link: '/r/widgets/runs/V-1/2' })]))
    open()
    expect(await screen.findByTestId('inbox-action')).toHaveTextContent('Open run')
  })

  it('phone: the action is full width (the 44 px height is the global touch rule, audited in e2e/touch-targets.spec.ts)', async () => {
    m.getAttention.mockResolvedValue(makeAttention(itemsOfEveryKind()))
    open()
    await screen.findAllByTestId('inbox-row')
    for (const a of screen.getAllByTestId('inbox-action')) expect(a.className).toContain('w-full')
  })
})

describe('InboxPage actions', () => {
  it('Mark reviewed calls the server, shows the result, and the row leaves with the refetch', async () => {
    const item = makeItem({ id: 'r', kind: 'needs_review', action: 'mark_reviewed', issue_number: 5 })
    m.getAttention.mockResolvedValueOnce(makeAttention([item])).mockResolvedValue(makeAttention([]))
    m.setReviewed.mockResolvedValue({})
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Mark reviewed' }))
    expect(m.setReviewed).toHaveBeenCalledWith('widgets', 5, true)
    await waitFor(() => expect(screen.getByTestId('inbox-empty')).toHaveTextContent('Nothing needs you.'))
    expect(screen.queryByTestId('inbox-row')).toBeNull()
  })

  it('shows the result on the row while the item is still listed', async () => {
    const item = makeItem({ id: 'r', kind: 'needs_review', action: 'mark_reviewed', issue_number: 5 })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.setReviewed.mockResolvedValue({})
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Mark reviewed' }))
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Marked as reviewed')
  })

  it('Retry merge runs the merge manager for that ticket on its board', async () => {
    const item = makeItem({ id: 'm', kind: 'merge_failed', action: 'retry_merge', issue_number: 3, workflow: 'dev' })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.runMerge.mockResolvedValue({ outcomes: [{ number: 3, outcome: 'merging', detail: '' }] })
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Retry merge' }))
    expect(m.runMerge).toHaveBeenCalledWith('widgets', 'dev', 3)
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Merging again')
  })

  it('Retry merge shows the server detail when the merge is refused', async () => {
    const item = makeItem({ id: 'm', kind: 'merge_failed', action: 'retry_merge', issue_number: 3, workflow: 'dev' })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.runMerge.mockResolvedValue({ outcomes: [{ number: 3, outcome: 'conflict', detail: 'The branch has a conflict.' }] })
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Retry merge' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The branch has a conflict.')
    expect(screen.getByTestId('inbox-row')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry merge' })).toBeEnabled()
  })

  it('Retry run resumes the run of that ticket', async () => {
    const item = makeItem({ id: 'f', kind: 'run_failed', action: 'retry_run', issue_number: 4 })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.retryIssue.mockResolvedValue({})
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Retry run' }))
    expect(m.retryIssue).toHaveBeenCalledWith('widgets', 4, { mode: 'resume' })
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Run restarted')
  })

  it('a refused action shows the server message on the row and keeps the row and the button', async () => {
    const item = makeItem({ id: 'f', kind: 'run_failed', action: 'retry_run', issue_number: 4 })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.retryIssue.mockRejectedValue(new Error('Issue 4 is already running'))
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Retry run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Issue 4 is already running')
    expect(screen.getByRole('button', { name: 'Retry run' })).toBeEnabled()
  })

  it('a double click sends one request', async () => {
    const item = makeItem({ id: 'f', kind: 'run_failed', action: 'retry_run', issue_number: 4 })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.retryIssue.mockReturnValue(new Promise(() => {}))
    open()
    const btn = await screen.findByRole('button', { name: 'Retry run' })
    await userEvent.dblClick(btn)
    expect(m.retryIssue).toHaveBeenCalledTimes(1)
    expect(btn).toBeDisabled()
  })
})

describe('InboxPage filters, empty and error states', () => {
  const two = () => makeAttention([
    makeItem({ id: '1', repo: 'widgets', repo_name: 'Widgets', kind: 'question', action: 'answer', title: 'One' }),
    makeItem({ id: '2', repo: 'blog', repo_name: 'Blog', kind: 'run_failed', action: 'retry_run', title: 'Two' }),
    makeItem({ id: '3', repo: 'blog', repo_name: 'Blog', kind: 'question', action: 'answer', title: 'Three' }),
  ])
  const titles = () => screen.getAllByTestId('inbox-title').map((t) => t.textContent)

  it('filters by repo and by kind, and keeps them in the URL', async () => {
    m.getAttention.mockResolvedValue(two())
    const { router } = open()
    await screen.findAllByTestId('inbox-row')
    await userEvent.click(screen.getByRole('button', { name: 'Blog' }))
    expect(titles()).toEqual(['Three', 'Two'])
    expect(router.state.location.search).toBe('?repo=blog')
    await userEvent.click(screen.getByRole('button', { name: 'Question' }))
    expect(titles()).toEqual(['Three'])
    expect(router.state.location.search).toBe('?repo=blog&kind=question')
    await userEvent.click(screen.getByRole('button', { name: 'Blog' }))
    expect(router.state.location.search).toBe('?kind=question')
  })

  it('survives a reload: the same URL gives the same list and pressed chips', async () => {
    m.getAttention.mockResolvedValue(two())
    open('?repo=blog&kind=run_failed')
    await screen.findAllByTestId('inbox-row')
    expect(titles()).toEqual(['Two'])
    expect(screen.getByRole('button', { name: 'Blog' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Run failed' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('says so when the filters match nothing, and clears them', async () => {
    m.getAttention.mockResolvedValue(two())
    const { router } = open('?repo=widgets&kind=run_failed')
    expect(await screen.findByTestId('inbox-empty')).toHaveTextContent('Nothing matches these filters.')
    await userEvent.click(screen.getByTestId('filters-clear'))
    expect(router.state.location.search).toBe('')
    expect(await screen.findAllByTestId('inbox-row')).toHaveLength(3)
  })

  it('empty state: "Nothing needs you."', async () => {
    m.getAttention.mockResolvedValue(makeAttention([]))
    open()
    expect(await screen.findByTestId('inbox-empty')).toHaveTextContent('Nothing needs you.')
    expect(screen.queryByTestId('inbox-row')).toBeNull()
  })

  it('shows a loading state, then an error with Retry', async () => {
    m.getAttention.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(makeAttention([makeItem()]))
    open()
    expect(screen.getByTestId('inbox-loading')).toBeInTheDocument()
    expect(await screen.findByTestId('inbox-error-state')).toHaveTextContent('boom')
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('inbox-row')).toBeInTheDocument()
  })
})
