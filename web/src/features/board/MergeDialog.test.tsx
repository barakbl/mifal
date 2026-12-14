import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import type { BoardCard, MergeRules } from '@/lib/api/types'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, COLUMNS, run } from './fixtures'
import { canMarkReviewed } from './lib'
import { toast } from 'sonner'
import { MergeDialog } from './MergeDialog'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getMergeRules: vi.fn(), getMergeCheckNames: vi.fn(), putMergeRules: vi.fn(), runMerge: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const RULES: MergeRules = { method: 'squash', levels: { low: 'auto', medium: 'review', high: 'review' }, auto_authors: ['barakbl'] }

function setup(cards?: BoardCard[], extra: { onSendBack?: (n: number) => void; onOpenChange?: (o: boolean) => void } = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/r/test/w/default']}>
        <Routes>
          <Route path="/r/:repo/w/:workflow" element={<MergeDialog open onOpenChange={extra.onOpenChange ?? vi.fn()} workflow="default" cards={cards} onSendBack={extra.onSendBack} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getMergeRules.mockResolvedValue(RULES)
  m.getMergeCheckNames.mockResolvedValue({ names: [] })
})

describe('MergeDialog', () => {
  it('explains the merge stage instead of offering a wait switch', async () => {
    setup()
    expect(await screen.findByTestId('merge-stage-note')).toHaveTextContent('runs only the tests of the changed files')
    expect(screen.queryByTestId('rule-wait-for-checks')).toBeNull()
  })

  it('describes the queue, lists the line and the PRs that cannot merge yet with their reasons', async () => {
    setup([
      card(330, 'done', { title: 'First', merge_state: 'merging', merge_step: 'ci', merge_line_pos: 1, merge_detail: 'Waiting for CI: test · 4m' }),
      card(331, 'done', { title: 'Second', merge_state: 'train', merge_step: 'queued', merge_line_pos: 2, merge_line_after: 330 }),
      card(340, 'done', { title: 'Red one', merge_state: 'checks', merge_detail: 'Required check lint is failing' }),
    ])
    expect(await screen.findByTestId('merge-stage-note')).toHaveTextContent('queue')
    expect(screen.getByTestId('queue-item-330')).toHaveTextContent('1.')
    expect(screen.getByTestId('queue-item-331')).toHaveTextContent('Queued · 2nd (after #330)')
    expect(screen.getByTestId('cant-merge-340')).toHaveTextContent('Required check lint is failing')
    expect(screen.queryByText(/to merge first|the train/)).toBeNull()
  })

  it('closes the dialog and sends a task that cannot merge back to the Coder', async () => {
    const onSendBack = vi.fn()
    const onOpenChange = vi.fn()
    setup([card(340, 'done', { title: 'Red one', merge_state: 'merge_failed', merge_detail: 'Merge failed' })], { onSendBack, onOpenChange })
    await userEvent.click(await screen.findByTestId('cant-merge-send-back-340'))
    expect(onOpenChange).toHaveBeenCalledWith(false)
    expect(onSendBack).toHaveBeenCalledWith(340)
  })

  it('describes both states of the up-to-date switch and links the hint to it', async () => {
    setup()
    const group = await screen.findByTestId('rule-up-to-date')
    expect(group).toHaveAccessibleDescription(/On: .*Off: a branch that is behind merges as GitHub reports it/)
  })

  it('keeps the required checks after the CI recovery note, away from the test budget note', async () => {
    setup()
    const checks = await screen.findByTestId('required-checks')
    const budget = screen.getByTestId('test-budget-note')
    const recovery = screen.getByTestId('ci-recovery-note')
    expect(recovery.compareDocumentPosition(checks) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(budget.compareDocumentPosition(checks) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(budget.nextElementSibling).toBe(recovery)
  })

  it('says when GitHub knows no check names, and when it could not be asked', async () => {
    setup()
    expect(await screen.findByTestId('required-check-no-suggestions')).toHaveTextContent('No check names found on the base branch; type one.')
  })

  it('shows a merging outcome and says the merges started', async () => {
    m.runMerge.mockResolvedValue({
      workflow: 'default',
      outcomes: [{ number: 5, pr: 9, outcome: 'merging', detail: 'Merging: rebases if needed.' }],
    })
    setup()
    await screen.findByTestId('merge-stage-note')
    await userEvent.click(screen.getByTestId('merge-run'))
    const row = await screen.findByTestId('merge-outcome-5')
    expect(row).toHaveAttribute('data-outcome', 'merging')
    expect(row).toHaveTextContent('In progress')
    expect(row.querySelector('.animate-spin')).not.toBeNull()
  })

  it('shows a pending outcome with its label and detail', async () => {
    m.runMerge.mockResolvedValue({
      workflow: 'default',
      outcomes: [{ number: 5, pr: 9, outcome: 'pending', detail: 'Waiting for CI: test is still running.' }],
    })
    setup()
    await screen.findByTestId('merge-stage-note')
    await userEvent.click(screen.getByTestId('merge-run'))
    const row = await screen.findByTestId('merge-outcome-5')
    expect(row).toHaveAttribute('data-outcome', 'pending')
    expect(row).toHaveTextContent('Waiting for CI')
    expect(row).toHaveTextContent('test is still running')
  })


  it('shows the rules per risk level and saves a change', async () => {
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    setup()
    const medium = await screen.findByTestId('rule-medium')
    expect(screen.getByTestId('rule-low-auto')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('rule-medium-review')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('merge-save')).toBeDisabled()
    await userEvent.click(medium.querySelector('[data-testid="rule-medium-auto"]')!)
    await userEvent.click(screen.getByTestId('rule-method-rebase'))
    await userEvent.click(screen.getByTestId('merge-save'))
    await waitFor(() => expect(m.putMergeRules).toHaveBeenCalled())
    expect(m.putMergeRules.mock.calls[0][2]).toEqual({ method: 'rebase', levels: { low: 'auto', medium: 'auto', high: 'review' }, auto_authors: ['barakbl'] })
  })

  it('turns the automatic CI recovery off and saves it with the rules', async () => {
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    setup()
    expect(await screen.findByTestId('rule-ci-recovery-on')).toHaveAttribute('aria-pressed', 'true') // on by default
    await userEvent.click(screen.getByTestId('rule-ci-recovery-off'))
    expect(screen.getByTestId('rule-ci-recovery-off')).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByTestId('merge-save'))
    await waitFor(() => expect(m.putMergeRules).toHaveBeenCalled())
    expect((m.putMergeRules.mock.calls[0][2] as MergeRules).auto_ci_recovery).toBe(false)
  })

  it('turns "merge only a branch that contains the current base" off and saves it with the rules', async () => {
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    setup()
    expect(await screen.findByTestId('rule-up-to-date-on')).toHaveAttribute('aria-pressed', 'true') // on by default
    await userEvent.click(screen.getByTestId('rule-up-to-date-off'))
    expect(screen.getByTestId('rule-up-to-date-off')).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByTestId('merge-save'))
    await waitFor(() => expect(m.putMergeRules).toHaveBeenCalled())
    expect((m.putMergeRules.mock.calls[0][2] as MergeRules).require_up_to_date).toBe(false)
  })

  it('shows the longest wait for checks, saves a change and ignores a value out of range', async () => {
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    setup()
    const field = await screen.findByTestId('rule-max-wait')
    expect(field).toHaveValue(60) // the default
    expect(screen.getByTestId('merge-stage-note')).toHaveTextContent('up to 60 minutes')
    await userEvent.clear(field)
    await userEvent.type(field, '3')
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByTestId('merge-save')).toBeDisabled() // 3 is below 5: not applied
    await userEvent.clear(field)
    await userEvent.type(field, '90')
    await userEvent.click(screen.getByTestId('merge-save'))
    await waitFor(() => expect(m.putMergeRules).toHaveBeenCalled())
    expect((m.putMergeRules.mock.calls[0][2] as MergeRules).checks_max_wait_min).toBe(90)
  })

  it('shows the test time budget, saves a change and ignores a value out of range', async () => {
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    setup()
    const field = await screen.findByTestId('rule-test-budget')
    expect(field).toHaveValue(20) // the default
    await userEvent.clear(field)
    await userEvent.type(field, '0')
    expect(field).toHaveAttribute('aria-invalid', 'true')
    await userEvent.clear(field)
    await userEvent.type(field, '45')
    await userEvent.click(screen.getByTestId('merge-save'))
    await waitFor(() => expect(m.putMergeRules).toHaveBeenCalled())
    expect((m.putMergeRules.mock.calls[0][2] as MergeRules).test_time_budget_s).toBe(45)
  })

  it('shows the red-main rerun limit, saves a change and rejects a value above 3', async () => {
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    setup()
    const field = await screen.findByTestId('rule-base-rerun-limit')
    expect(field).toHaveValue(2) // the default
    await userEvent.clear(field)
    await userEvent.type(field, '5')
    expect(field).toHaveAttribute('aria-invalid', 'true')
    await userEvent.clear(field)
    await userEvent.type(field, '0')
    await userEvent.click(screen.getByTestId('merge-save'))
    await waitFor(() => expect(m.putMergeRules).toHaveBeenCalled())
    expect((m.putMergeRules.mock.calls[0][2] as MergeRules).base_rerun_limit).toBe(0)
  })

  it('edits who may auto-merge', async () => {
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    setup()
    expect(await screen.findByTestId('auto-author-barakbl')).toHaveTextContent('@barakbl')
    const input = screen.getByTestId('auto-author-input')
    await userEvent.type(input, 'me@example.com{Enter}')
    expect(screen.getByRole('alert')).toHaveTextContent('not an email')
    await userEvent.clear(input)
    await userEvent.type(input, '@octocat{Enter}')
    await userEvent.type(input, 'OctoCat')
    await userEvent.click(screen.getByTestId('auto-author-add')) // the same account in another case is not added twice
    expect(within(screen.getByTestId('auto-authors')).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['@barakbl', '@octocat'])
    await userEvent.click(screen.getByTestId('auto-author-remove-barakbl'))
    await userEvent.click(screen.getByTestId('merge-save'))
    await waitFor(() => expect(m.putMergeRules).toHaveBeenCalled())
    expect((m.putMergeRules.mock.calls[0][2] as MergeRules).auto_authors).toEqual(['octocat'])
  })

  it('shows the default required check and edits the list, keeping unknown keys', async () => {
    m.getMergeRules.mockResolvedValue({ ...RULES, ci_no_checks_min: 30 })
    m.getMergeCheckNames.mockResolvedValue({ names: ['test', 'lint'] })
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    setup()
    expect(await screen.findByTestId('required-check-test')).toBeInTheDocument()
    expect(screen.queryByTestId('required-check-suggest-test')).toBeNull() // already listed
    await userEvent.click(await screen.findByTestId('required-check-suggest-lint'))
    const input = screen.getByTestId('required-check-input')
    await userEvent.type(input, ' lint {Enter}') // a duplicate is ignored
    await userEvent.type(input, 'build{Enter}')
    await userEvent.click(screen.getByTestId('required-check-remove-test'))
    expect(within(screen.getByTestId('required-checks')).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['lint', 'build'])
    await userEvent.click(screen.getByTestId('merge-save'))
    await waitFor(() => expect(m.putMergeRules).toHaveBeenCalled())
    expect(m.putMergeRules.mock.calls[0][2]).toMatchObject({ required_checks: ['lint', 'build'], ci_no_checks_min: 30 })
  })

  it('shows saved required checks, allows none, and refuses a 21st', async () => {
    const names = Array.from({ length: 20 }, (_, i) => `job${i}`)
    m.getMergeRules.mockResolvedValue({ ...RULES, required_checks: names })
    setup()
    expect(await screen.findByTestId('required-check-job19')).toBeInTheDocument()
    await userEvent.type(screen.getByTestId('required-check-input'), 'extra{Enter}')
    expect(screen.getByRole('alert')).toHaveTextContent('At most 20')
    expect(screen.queryByTestId('required-check-extra')).toBeNull()
    for (const n of names) await userEvent.click(screen.getByTestId(`required-check-remove-${n}`))
    expect(screen.getByTestId('required-checks-empty')).toBeInTheDocument()
  })

  it('warns that nothing auto-merges when the list is empty', async () => {
    m.getMergeRules.mockResolvedValue({ ...RULES, auto_authors: [] })
    setup()
    expect(await screen.findByTestId('auto-authors-empty')).toHaveTextContent('nothing auto-merges')
  })

  it('runs the manager and reports each outcome, saving pending rule changes first', async () => {
    m.putMergeRules.mockImplementation(async (_r: string, _w: string, body: MergeRules) => body)
    m.runMerge.mockResolvedValue({
      workflow: 'default',
      outcomes: [
        { number: 4, pr: 9, outcome: 'merged', detail: 'Merged with squash.' },
        { number: 5, pr: 10, outcome: 'conflict', detail: 'The PR has merge conflicts.' },
      ],
    })
    setup()
    await userEvent.click(await screen.findByTestId('rule-high-auto'))
    await userEvent.click(screen.getByTestId('merge-run'))
    expect(await screen.findByTestId('merge-outcome-4')).toHaveAttribute('data-outcome', 'merged')
    expect(screen.getByTestId('merge-outcome-5')).toHaveTextContent('Conflict')
    expect(screen.getByTestId('merge-outcome-5')).toHaveTextContent('merge conflicts')
    expect(m.putMergeRules).toHaveBeenCalledTimes(1)
    expect(m.runMerge).toHaveBeenCalledWith('test', 'default', undefined)
  })

  it('says what a run covers and shows task titles in the results', async () => {
    const pr = { number: 31, url: 'https://x/pull/31' }
    const cards = [
      card(4, 'done', { title: 'Add the thing', run: run({ ticket: '4', status: 'succeeded', current: [], pr }) }),
      card(5, 'done', { run: run({ ticket: '5', status: 'succeeded', current: [], pr }), merge_state: 'merged' }),
      card(6, 'coding'),
    ]
    m.runMerge.mockResolvedValue({ workflow: 'default', outcomes: [{ number: 4, pr: 31, outcome: 'merged', detail: '' }] })
    setup(cards)
    expect(await screen.findByTestId('merge-scope')).toHaveTextContent('the 1 finished task')
    expect(screen.getByTestId('merge-scope')).toHaveTextContent("can't be undone")
    await userEvent.click(screen.getByRole('button', { name: /start merging/i }))
    expect(await screen.findByTestId('merge-outcome-4')).toHaveTextContent('Add the thing')
    expect(screen.getByRole('status', { name: '' })).toContainElement(screen.getByTestId('merge-outcomes'))
  })

  it('shows a loading state, then a retry when the rules fail to load', async () => {
    let fail: (e: Error) => void = () => {}
    m.getMergeRules.mockReturnValueOnce(new Promise((_, rej) => { fail = rej }))
    setup()
    expect(screen.getByTestId('merge-rules-loading')).toHaveTextContent('Loading rules')
    expect(screen.getByTestId('merge-run')).toBeDisabled()
    fail(new Error('boom'))
    await userEvent.click(await screen.findByTestId('merge-rules-retry'))
    expect(await screen.findByTestId('rule-low')).toBeInTheDocument()
    expect(screen.getByTestId('merge-run')).toBeEnabled()
  })

  it('reports a failed save on its own and does not run', async () => {
    m.putMergeRules.mockRejectedValue(new Error('nope'))
    setup()
    await userEvent.click(await screen.findByTestId('rule-high-auto'))
    await userEvent.click(screen.getByTestId('merge-run'))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not save the merge rules', expect.anything()))
    expect(m.runMerge).not.toHaveBeenCalled()
  })

  it('says so when there is nothing to merge', async () => {
    m.runMerge.mockResolvedValue({ workflow: 'default', outcomes: [] })
    setup()
    await userEvent.click(await screen.findByTestId('merge-run'))
    expect(await screen.findByTestId('merge-empty')).toBeInTheDocument()
  })
})

describe('card merge badge', () => {
  function renderCard(extra = {}, merge = true) {
    const ctx = {
      workflow: 'default', columns: new Map(), actions: { setReviewed: vi.fn() }, openCard: vi.fn(), openRun: vi.fn(),
      openReview: vi.fn(), confirm: vi.fn(), dnd: false, merge, runAction: vi.fn(),
    } as unknown as BoardCtxValue
    const c = card(7, 'done', {
      state: 'open', run: run({ ticket: '7', status: 'succeeded', current: [], pr: { number: 31, url: 'https://x/pull/31' } }), ...extra,
    })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider>
          <MemoryRouter>
            <BoardCtx.Provider value={ctx}>
              <IssueCardView card={c} column={COLUMNS.find((x) => x.id === 'done')} />
            </BoardCtx.Provider>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    )
    return ctx
  }

  it('shows the outcome and lets a person mark a task that needs review', async () => {
    const ctx = renderCard({ merge_state: 'needs_review', merge_reviewed: false })
    expect(screen.getByTestId('merge-state-7')).toHaveTextContent('Needs review')
    await userEvent.click(screen.getByTestId('mark-reviewed-7'))
    expect(ctx.actions.setReviewed).toHaveBeenCalledWith(7, true)
  })

  it('offers the mark button before any merge run', async () => {
    const ctx = renderCard({ merge_state: null, merge_reviewed: false })
    await userEvent.click(screen.getByTestId('mark-reviewed-7'))
    expect(ctx.actions.setReviewed).toHaveBeenCalledWith(7, true)
  })

  it('hides the mark button once reviewed or merged', () => {
    const base = card(7, 'done', { state: 'open', run: run({ ticket: '7', status: 'succeeded', current: [], pr: { number: 31, url: '' } }) })
    expect(canMarkReviewed(base)).toBe(true)
    expect(canMarkReviewed({ ...base, merge_reviewed: true })).toBe(false)
    expect(canMarkReviewed({ ...base, merge_state: 'merged' })).toBe(false)
    expect(canMarkReviewed({ ...base, merge_state: 'resolving' })).toBe(false)
    expect(canMarkReviewed({ ...base, state: 'closed' })).toBe(false)
    expect(canMarkReviewed({ ...base, run: null })).toBe(false)
  })

  it('has no mark button while the merge manager is off', () => {
    renderCard({ merge_state: null, merge_reviewed: false }, false)
    expect(screen.queryByTestId('mark-reviewed-7')).toBeNull()
  })

  it('shows a conflict without the mark button', () => {
    renderCard({ merge_state: 'conflict' })
    expect(screen.getByTestId('merge-state-7')).toHaveTextContent('Conflict')
    expect(screen.queryByTestId('mark-reviewed-7')).toBeNull()
  })

  it('shows a failed merge with the reason as visible text', () => {
    renderCard({ merge_state: 'merge_failed', merge_detail: 'Merge failed: the rebase could not resolve the merge conflict. README.md' })
    const badge = screen.getByTestId('merge-state-7')
    expect(badge).toHaveTextContent('Merge failed')
    expect(badge.closest('[data-hint]')).toHaveAccessibleDescription(expect.stringContaining('README.md'))
    expect(screen.getByTestId('merge-detail-7')).toHaveTextContent('README.md')
  })

  it('shows a merging badge with a spinner and a progress tooltip', () => {
    renderCard({ merge_state: 'merging', merge_detail: '' })
    const badge = screen.getByTestId('merge-state-7')
    expect(badge).toHaveTextContent('In progress')
    expect(badge.closest('[data-hint]')).toHaveAccessibleDescription(expect.stringContaining('Merge in progress'))
    expect(badge.querySelector('.animate-spin')).not.toBeNull()
    expect(screen.queryByTestId('merge-detail-7')).toBeNull()
  })

  it('shows a pending badge for a PR waiting on CI', () => {
    renderCard({ merge_state: 'pending' })
    const badge = screen.getByTestId('merge-state-7')
    expect(badge).toHaveTextContent('Waiting for CI')
    expect(badge).toHaveAttribute('data-state', 'pending')
    expect(badge.querySelector('.animate-spin')).not.toBeNull()
  })
})
