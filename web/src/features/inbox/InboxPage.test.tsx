import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { itemsOfEveryKind, makeAttention, makeItem } from './fixtures'
import InboxPage from './InboxPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn(), answerStepTime: vi.fn(), setReviewed: vi.fn(), runMerge: vi.fn(), retryIssue: vi.fn(), explore: vi.fn(), listRepos: vi.fn() } }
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
    expect(act('question')).toHaveAttribute('href', '/r/widgets/runs/T-1/1#answer')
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
  it('Mark reviewed calls the server, shows the result, and the list is refetched after the result time', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      const item = makeItem({ id: 'r', kind: 'needs_review', action: 'mark_reviewed', issue_number: 5 })
      m.getAttention.mockResolvedValueOnce(makeAttention([item])).mockResolvedValue(makeAttention([]))
      m.setReviewed.mockResolvedValue({})
      open()
      await user.click(await screen.findByRole('button', { name: 'Mark reviewed for #5' }))
      expect(m.setReviewed).toHaveBeenCalledWith('widgets', 5, true)
      expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Marked as reviewed')
      // announced by a region that was already there, and the row (not the body) keeps the focus
      expect(screen.getByTestId('inbox-result').closest('[role="status"]')).not.toBeNull()
      expect(screen.getByTestId('inbox-row')).toHaveFocus()
      expect(m.getAttention).toHaveBeenCalledTimes(1) // not refetched yet: the result stays visible
      await act(async () => { await vi.advanceTimersByTimeAsync(4100) })
      await waitFor(() => expect(screen.getByTestId('inbox-empty')).toHaveTextContent('Nothing needs you.'))
      expect(screen.queryByTestId('inbox-row')).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows the result on the row while the item is still listed', async () => {
    const item = makeItem({ id: 'r', kind: 'needs_review', action: 'mark_reviewed', issue_number: 5 })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.setReviewed.mockResolvedValue({})
    open()
    await userEvent.click(await screen.findByRole('button', { name: /^Mark reviewed/ }))
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Marked as reviewed')
  })

  it('Retry merge runs the merge manager for that ticket on its board', async () => {
    const item = makeItem({ id: 'm', kind: 'merge_failed', action: 'retry_merge', issue_number: 3, workflow: 'dev' })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.runMerge.mockResolvedValue({ outcomes: [{ number: 3, outcome: 'merging', detail: '' }] })
    open()
    await userEvent.click(await screen.findByRole('button', { name: /^Retry merge/ }))
    expect(m.runMerge).toHaveBeenCalledWith('widgets', 'dev', 3)
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Merging again')
  })

  it('Retry merge shows the server detail when the merge is refused', async () => {
    const item = makeItem({ id: 'm', kind: 'merge_failed', action: 'retry_merge', issue_number: 3, workflow: 'dev' })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.runMerge.mockResolvedValue({ outcomes: [{ number: 3, outcome: 'conflict', detail: 'The branch has a conflict.' }] })
    open()
    await userEvent.click(await screen.findByRole('button', { name: /^Retry merge/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The branch has a conflict.')
    expect(screen.getByTestId('inbox-row')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Retry merge/ })).toBeEnabled()
  })

  it('Retry run resumes the run of that ticket', async () => {
    const item = makeItem({ id: 'f', kind: 'run_failed', action: 'retry_run', issue_number: 4 })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.retryIssue.mockResolvedValue({})
    open()
    await userEvent.click(await screen.findByRole('button', { name: /^Retry run/ }))
    expect(m.retryIssue).toHaveBeenCalledWith('widgets', 4, { mode: 'resume' })
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Run restarted from the failed step')
  })

  it('Verify repo starts the exploring in verify mode for a part with no tests', async () => {
    const item = makeItem({ id: 'c', kind: 'setup', action: 'verify_repo', issue_number: null, title: 'Check coverage', link: '/r/widgets/knowledge' })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.explore.mockResolvedValue({})
    open()
    await userEvent.click(await screen.findByRole('button', { name: /^Verify repo/ }))
    expect(m.explore).toHaveBeenCalledWith('widgets', { mode: 'verify' })
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Verifying the repo')
  })

  it('the retry buttons say what they do and name the ticket; a pending one is busy', async () => {
    m.getAttention.mockResolvedValue(makeAttention([
      makeItem({ id: 'f', kind: 'run_failed', action: 'retry_run', issue_number: 4 }),
      makeItem({ id: 'm', kind: 'merge_failed', action: 'retry_merge', issue_number: 3, workflow: 'dev' }),
    ]))
    m.retryIssue.mockReturnValue(new Promise(() => {}))
    open()
    const run = await screen.findByRole('button', { name: 'Retry run for #4' })
    expect(document.body).toHaveTextContent('Resume from the failed step')
    expect(document.body).toHaveTextContent('Run the merge again')
    expect(screen.getByRole('button', { name: 'Retry merge for #3' })).toBeInTheDocument()
    await userEvent.click(run)
    expect(run).toHaveAttribute('aria-busy', 'true')
  })

  it('a refused action shows the server message on the row and keeps the row and the button', async () => {
    const item = makeItem({ id: 'f', kind: 'run_failed', action: 'retry_run', issue_number: 4 })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.retryIssue.mockRejectedValue(new Error('Issue 4 is already running'))
    open()
    await userEvent.click(await screen.findByRole('button', { name: /^Retry run/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Issue 4 is already running')
    expect(screen.getByRole('button', { name: /^Retry run/ })).toBeEnabled()
  })

  it('a double click sends one request', async () => {
    const item = makeItem({ id: 'f', kind: 'run_failed', action: 'retry_run', issue_number: 4 })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    m.retryIssue.mockReturnValue(new Promise(() => {}))
    open()
    const btn = await screen.findByRole('button', { name: /^Retry run/ })
    await userEvent.dblClick(btn)
    expect(m.retryIssue).toHaveBeenCalledTimes(1)
    expect(btn).toBeDisabled()
  })
})

describe('InboxPage kinds', () => {
  it('base_red: its label, the Open board action, and right after merge_failed', async () => {
    m.getAttention.mockResolvedValue(makeAttention([
      makeItem({ id: 'rf', kind: 'run_failed', action: 'retry_run', title: 'Failed', issue_number: 4 }),
      makeItem({ id: 'br', kind: 'base_red', action: 'rerun_base', title: 'main is red at abc1234', issue_number: null, since: '2026-12-02T09:00:00Z', link: '/r/widgets/w/default' }),
      makeItem({ id: 'mf', kind: 'merge_failed', action: 'retry_merge', title: 'Merge', issue_number: 3, workflow: 'dev' }),
    ]))
    open()
    const rows = await screen.findAllByTestId('inbox-row')
    expect(rows.map((r) => r.getAttribute('data-kind'))).toEqual(['merge_failed', 'base_red', 'run_failed'])
    const red = within(rowOf('base_red'))
    expect(red.getByTestId('inbox-kind')).toHaveTextContent('Main is red')
    expect(red.getByTestId('inbox-action')).toHaveTextContent('Open board')
    expect(red.getByTestId('inbox-action')).toHaveAttribute('href', '/r/widgets/w/default')
  })

  it('usage_limit is informational: no button or link, only when it ends', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'u', kind: 'usage_limit', action: 'wait', issue_number: null, summary: 'mifal paused until 14:30: Claude usage limit' })]))
    open()
    const row = within(await screen.findByTestId('inbox-row'))
    expect(row.getByTestId('inbox-info')).toHaveTextContent('Waiting until 14:30')
    expect(row.queryByTestId('inbox-action')).toBeNull()
    expect(row.queryByRole('link')).toBeNull()
    expect(row.queryByRole('button')).toBeNull()
    expect(row.queryByText(/#\d+/)).toBeNull() // no issue number to show
  })

  it('agents_killed is one card for the agents that were stopped together, with a link to the board (#1490)', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({
      id: 'k', kind: 'agents_killed', action: 'open_board', issue_number: null, title: '4 agents were stopped from outside', link: '/r/widgets',
      summary: 'The agents of #1479, #1481, #1485 and #1486 were stopped within 6 seconds, probably by `pkill -f "playwright test"` (Coder of #1471). They continue by themselves.',
    })]))
    open()
    const row = within(await screen.findByTestId('inbox-row'))
    expect(row.getByTestId('inbox-kind')).toHaveTextContent('Agents stopped from outside')
    expect(row.getByText(/#1479, #1481, #1485 and #1486/)).toBeInTheDocument()
    expect(row.getByTestId('inbox-action')).toHaveTextContent('Open board')
    expect(row.getByTestId('inbox-action')).toHaveAttribute('href', '/r/widgets')
  })

  it('net_result is one row that opens the gauges page (#1480)', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({
      id: 'n', kind: 'net_result', action: 'open_board', issue_number: null, title: 'The safety net has a result', link: '/r/widgets/net/gauges',
      summary: 'The safety net is done: every target is met. After 3 rounds: Things it does 100%, Code the tests run 93%, Mistakes the tests catch 84%.',
    })]))
    open()
    const row = within(await screen.findByTestId('inbox-row'))
    expect(row.getByTestId('inbox-kind')).toHaveTextContent('Safety net')
    expect(row.getByText(/every target is met/)).toBeInTheDocument()
    expect(row.getByTestId('inbox-action')).toHaveAttribute('href', '/r/widgets/net/gauges')
  })

  it('more_time shows the three answers on the row and a link to the run', async () => {
    m.answerStepTime.mockResolvedValue({})
    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 't', kind: 'more_time', action: 'more_time', issue_number: 4, link: '/r/widgets/runs/4/1' })]))
    open()
    const row = within(await screen.findByTestId('inbox-row'))
    expect(row.getByTestId('step-time-60')).toHaveTextContent('1 more hour')
    expect(row.getByTestId('step-time-120')).toHaveTextContent('2 more hours')
    expect(row.getByTestId('step-time-stop')).toHaveTextContent('Stop here')
    expect(row.getByTestId('inbox-action')).toHaveAttribute('href', '/r/widgets/runs/4/1')
    await userEvent.click(row.getByTestId('step-time-60'))
    await waitFor(() => expect(m.answerStepTime).toHaveBeenCalledWith('widgets', 4, { choice: 'extend', minutes: 60, step_id: null }))
  })

  it('the Answer link points at the question on the run page; links carry the ticket in their name', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'q', kind: 'question', action: 'answer', issue_number: 1, link: '/r/widgets/runs/1/1' })]))
    open()
    const a = await screen.findByTestId('inbox-action')
    expect(a).toHaveAccessibleName('Answer for #1')
    expect(a).toHaveAttribute('href', '/r/widgets/runs/1/1#answer')
  })

  it('web_access has its own icon and brain is coloured; the repo pill has a title', async () => {
    m.getAttention.mockResolvedValue(makeAttention([
      makeItem({ id: 'w', kind: 'web_access', action: 'allow_host', issue_number: 2 }),
      makeItem({ id: 'b', kind: 'brain', action: 'approve_brain', issue_number: null, link: '/r/widgets/knowledge' }),
    ]))
    open()
    await screen.findAllByTestId('inbox-row')
    expect(rowOf('web_access').querySelector('svg.lucide-globe')).not.toBeNull()
    expect(within(rowOf('brain')).getByTestId('inbox-kind').className).toContain('text-brand')
    expect(within(within(rowOf('brain')).getByTestId('inbox-repo')).getByText('Widgets')).toHaveAttribute('title', 'Widgets')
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

describe('InboxPage Lab entries (#1424)', () => {
  const lab = (over: Parameters<typeof makeItem>[0] = {}) => makeItem({
    id: 'lab1', kind: 'lab', action: 'review_experiment', issue_number: null, since: '2026-12-23T09:00:00+00:00', title: 'Does high effort help?',
    link: '/r/widgets/lab/15', summary: 'Experiment 15 waits for your approval, up to $26.00.',
    lab: { experiment_id: 15, question: 'Does high effort help?', budget_usd: 26, spent_usd: 0, verdict: null, result: null, change: null, min_difference: 0.05 }, ...over,
  })

  it('draws a waiting experiment with its number, date, spend limit, question and the promise, and opens its approval', async () => {
    m.getAttention.mockResolvedValue(makeAttention([lab()]))
    open()
    const row = within((await screen.findAllByTestId('inbox-row'))[0])
    expect(row.getByTestId('inbox-kind')).toHaveTextContent('Lab, experiment 15 · 23 Dec 2026')
    expect(row.getByTestId('inbox-title')).toHaveTextContent('Waits for your approval, up to $26.00')
    expect(row.getByTestId('inbox-question')).toHaveTextContent('Does high effort help?')
    expect(row.getByTestId('inbox-summary')).toHaveTextContent('Nothing is spent until you sign.')
    const action = row.getByTestId('inbox-action')
    expect(action).toHaveTextContent('Review and sign')
    expect(action).toHaveAttribute('href', '/r/widgets/lab/15')
    expect(action.className).toContain('bg-primary')
  })

  it('draws an ended experiment with its verdict and cost, and opens its result', async () => {
    m.getAttention.mockResolvedValue(makeAttention([lab({
      id: 'lab2', action: 'read_verdict', link: '/r/widgets/lab/13',
      lab: { experiment_id: 13, question: 'Does Sonnet beat Haiku?', budget_usd: 12, spent_usd: 9.84, verdict: 'leaning', result: { verdict: 'leaning', mean_difference: 0.04, low: -0.01, high: 0.09 } as never, change: null, min_difference: 0.05 },
    })]))
    open()
    const row = within((await screen.findAllByTestId('inbox-row'))[0])
    expect(row.getByTestId('inbox-title')).toHaveTextContent('Verdict: leaning to B')
    expect(row.getByTestId('inbox-summary')).toHaveTextContent('It cost $9.84.')
    expect(row.getByTestId('inbox-action')).toHaveTextContent('Read the verdict')
    expect(row.getByTestId('inbox-action')).toHaveAttribute('href', '/r/widgets/lab/13')
  })

  it('words an ended experiment in the unit and direction of its measure (lower is better)', async () => {
    m.getAttention.mockResolvedValue(makeAttention([lab({
      id: 'lab3', action: 'read_verdict', link: '/r/widgets/lab/14',
      lab: {
        experiment_id: 14, question: 'Is it faster?', budget_usd: 12, spent_usd: 3, verdict: 'leaning',
        result: { verdict: 'leaning', n: 5, leans: 'b', mean_difference: -0.4, low: -0.9, high: 0.1 } as never, change: null, min_difference: 0.5,
        measure: { id: 'plan_minutes', name: 'Planning time', unit: 'minutes', direction: 'lower' },
      },
    })]))
    open()
    const row = within((await screen.findAllByTestId('inbox-row'))[0])
    expect(row.getByTestId('inbox-title')).toHaveTextContent('Verdict: leaning to B')
    expect(row.getByTestId('inbox-summary')).toHaveTextContent('looks better by 0.4 minutes')
  })

  it('makes no Lab request: the entry carries everything', async () => {
    m.getAttention.mockResolvedValue(makeAttention([lab()]))
    open()
    await screen.findAllByTestId('inbox-row')
    expect(Object.keys(m).filter((k) => /lab/i.test(k))).toEqual([])
  })
})
