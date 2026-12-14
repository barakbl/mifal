import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { TooltipProvider } from '@/components/ui/tooltip'
import type { BoardCard } from '@/lib/api/types'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column, run } from './fixtures'
import { availableActions } from './lib'

vi.mock('@/lib/api/client', async (orig) => ({ ...(await orig<typeof import('@/lib/api/client')>()), api: {} }))

const pr = { number: 70, url: 'https://github.com/acme/widgets/pull/70' }
const finished = () => run({ ticket: '7', seq: 2, status: 'succeeded', current: [], pr })

function renderCard(c: BoardCard, extra: Partial<BoardCtxValue> = {}) {
  const openCard = vi.fn()
  const ctx = {
    workflow: 'default', columns: new Map(), actions: { setReviewed: vi.fn(), markReady: vi.fn(() => Promise.resolve()) }, openCard, openRun: vi.fn(),
    openReview: vi.fn(), confirm: vi.fn(), dnd: false, merge: true, runAction: vi.fn(), ...extra,
  } as unknown as BoardCtxValue
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter>
          <BoardCtx.Provider value={ctx}>
            <IssueCardView card={c} column={column('done', 'Done', 'done')} />
          </BoardCtx.Provider>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return openCard
}

describe('merge states on the card', () => {
  const failed = (extra: Partial<BoardCard> = {}) => card(7, 'done', {
    run: finished(), merge_state: 'merge_failed', merge_run_seq: 1,
    merge_detail: 'Merge failed: tests.\n/var/folders/xx/pytest-of-me/pytest-1\n5 failed',
    merge_summary: 'Tests failed after rebase: 5 failed in tests/test_move_rules.py', ...extra,
  })

  it('shows the summary, not the raw detail', () => {
    renderCard(failed())
    const el = screen.getByTestId('merge-detail-7')
    expect(el).toHaveTextContent('Tests failed after rebase: 5 failed in tests/test_move_rules.py')
    expect(el.textContent).not.toContain('/var/folders')
    expect(el.className).toContain('line-clamp-2')
  })

  it('falls back to the detail when the API sent no summary', () => {
    renderCard(failed({ merge_summary: null, merge_detail: 'Merge failed: x.' }))
    expect(screen.getByTestId('merge-detail-7')).toHaveTextContent('Merge failed: x.')
  })

  it('opens the run that owns the failed stage at its Merge section', async () => {
    const openCard = renderCard(failed())
    await userEvent.click(screen.getByRole('button', { name: /^Open #7/ }))
    expect(openCard).toHaveBeenCalledWith(7, { ticket: '7', seq: 1 }, '#merge')
  })

  it('a merging card says what it waits for and offers no Mark reviewed', () => {
    const c = card(7, 'done', { run: finished(), merge_state: 'merging', merge_detail: 'Waiting for CI: test · 6m' })
    renderCard(c)
    expect(screen.getByTestId('merge-wait-7')).toHaveTextContent('Waiting for CI: test · 6m')
    expect(screen.queryByText(/mark reviewed/i)).not.toBeInTheDocument()
    expect(availableActions(c, column('done', 'Done', 'done'), { merge: true })).not.toContain('mark_reviewed')
  })

  it('a card with the Draft gate offers Mark ready, which calls markReady', async () => {
    const markReady = vi.fn(() => Promise.resolve())
    const c = card(7, 'done', { run: finished(), merge_state: 'draft', merge_detail: 'The PR is a draft; mark it ready for review.' })
    renderCard(c, { actions: { setReviewed: vi.fn(), markReady } as unknown as BoardCtxValue['actions'] })
    await userEvent.click(screen.getByTestId('mark-ready-7'))
    expect(markReady).toHaveBeenCalledWith(7)
    expect(availableActions(c, column('done', 'Done', 'done'), { merge: true })).toContain('mark_ready')
  })

  it('disables Mark PR ready for review while the request is pending', async () => {
    const markReady = vi.fn(() => new Promise<void>(() => {})) // never resolves
    const c = card(7, 'done', { run: finished(), merge_state: 'draft', merge_detail: 'The PR is a draft; mark it ready for review.' })
    renderCard(c, { actions: { setReviewed: vi.fn(), markReady } as unknown as BoardCtxValue['actions'] })
    const button = screen.getByTestId('mark-ready-7')
    expect(button).toHaveTextContent('Mark PR ready for review')
    await userEvent.click(button)
    expect(button).toBeDisabled()
    await userEvent.click(button)
    expect(markReady).toHaveBeenCalledTimes(1)
  })

  it('disables the button while the menu (or the board) already has the request in flight', () => {
    const c = card(7, 'done', { run: finished(), merge_state: 'draft', merge_detail: 'draft' })
    renderCard(c, { actions: { setReviewed: vi.fn(), markReady: vi.fn(), markingReady: new Set([7]) } as unknown as BoardCtxValue['actions'] })
    expect(screen.getByTestId('mark-ready-7')).toBeDisabled()
  })

  it('shows a muted Low priority badge on a low-priority card', () => {
    renderCard(card(7, 'ready', { low_priority: true }))
    expect(screen.getByTestId('low-priority-7')).toHaveTextContent('Low priority')
    expect(screen.queryByTestId('low-priority-8')).toBeNull()
  })

  it('shows no badge on a normal card', () => {
    renderCard(card(7, 'ready'))
    expect(screen.queryByTestId('low-priority-7')).toBeNull()
  })

  it('names the queued position for assistive technology with text, not an aria-label on a plain span', () => {
    renderCard(card(7, 'done', { run: finished(), merge_state: 'merging', merge_step: 'queued', merge_line_pos: 2 }))
    const badge = screen.getByTestId('merge-state-7')
    expect(badge).not.toHaveAttribute('aria-label')
    expect(badge.querySelector('.sr-only')).toHaveTextContent('Queued, number 2 in line')
    expect(badge.querySelector('span[aria-hidden="true"]')).toHaveTextContent('Queued · #2')
  })

  it('the CI line is a status region with a hidden spinner', () => {
    renderCard(card(7, 'in-progress', { run: run({ ticket: '7', seq: 1, status: 'running', ci: 'CI: 3 of 8 checks' }) }))
    const line = screen.getByTestId('ci-line-7')
    expect(line).toHaveAttribute('role', 'status')
    expect(line).toHaveTextContent('CI: 3 of 8 checks')
    expect(line.querySelector('[aria-hidden="true"]')).not.toBeNull()
  })

  it('does not clamp the merge wait text, so the whole reason can be read', () => {
    const detail = 'Waiting for #3 and #4 to merge first, then the base branch is rebased and the tests run again'
    renderCard(card(7, 'done', { run: finished(), merge_state: 'merging', merge_detail: detail }))
    const el = screen.getByTestId('merge-wait-7')
    expect(el).toHaveTextContent(detail)
    expect(el.className).not.toContain('line-clamp')
    expect(el.className).toContain('break-words')
  })

  it('links each overlapping ticket and names the badge for assistive technology', () => {
    renderCard(card(7, 'ready', { overlaps: [2, 5] }))
    const badge = screen.getByTestId('overlap-7')
    expect(badge).toHaveAccessibleName('Overlaps with tickets #2, #5')
    expect(screen.getByTestId('overlap-link-7-2')).toHaveAttribute('href', expect.stringMatching(/\/2$/))
    expect(screen.getByTestId('overlap-link-7-5')).toHaveTextContent('#5')
  })

  it('lists every reason in the hint of a not-done card and wraps the clamped one', () => {
    const review = { kind: 'not_done', node_name: 'Check', questions: [], reasons: ['first long reason', 'second reason'], answered: false, since: null } as unknown as NonNullable<BoardCard['run']>['review']
    renderCard(card(7, 'review', { run: run({ ticket: '7', seq: 1, status: 'running', review }) }))
    const p = screen.getByTestId('review-reason-7')
    expect(p.className).toContain('break-words')
    expect(p).toHaveTextContent('(+1 more)')
  })

  it('offers no Mark ready on other gates', () => {
    const c = card(7, 'done', { run: finished(), merge_state: 'needs_review' })
    renderCard(c)
    expect(screen.queryByTestId('mark-ready-7')).not.toBeInTheDocument()
    expect(availableActions(c, column('done', 'Done', 'done'), { merge: true })).not.toContain('mark_ready')
  })

  it('keeps the needs-a-workflow and umbrella explanations out of the card (they are hints on the chips)', () => {
    renderCard(card(7, 'backlog', { needs_workflow: true, umbrella: true }))
    expect(screen.getByTestId('needs-workflow-7')).toBeInTheDocument()
    expect(screen.getByTestId('umbrella-7')).toBeInTheDocument()
    expect(screen.queryByTestId('needs-workflow-hint-7')).toBeNull()
    expect(screen.queryByTestId('umbrella-hint-7')).toBeNull()
  })

  const turn = (extra: Partial<BoardCard> = {}) => card(7, 'done', {
    run: finished(), merge_state: 'merging', merge_step: 'ci', merge_line_pos: 1,
    merge_step_started_at: new Date(Date.now() - 4 * 60_000).toISOString(), ...extra,
  })

  it('a card in its turn shows the live step with its elapsed time, a labelled icon and a polite live region', () => {
    renderCard(turn({ merge_detail: 'Waiting for CI: test · 4m' }), { turnSeconds: [540, 540, 540] })
    const text = screen.getByTestId('merge-step-text-7')
    expect(text).toHaveTextContent('CI: test · 4m of ~9m')
    expect(text).not.toHaveAttribute('aria-live')
    // the live region holds the step label only: the minutes do not make it announce again every minute
    expect(screen.getByTestId('merge-step-live-7')).toHaveAttribute('aria-live', 'polite')
    expect(screen.getByTestId('merge-step-live-7')).toHaveTextContent(/^CI: test\./)
    expect(screen.getByTestId('merge-step-live-7')).not.toHaveTextContent('4m')
    expect(screen.getByTestId('merge-step-7').querySelector('[aria-label="Waiting for CI"]')).not.toBeNull()
    expect(screen.queryByTestId('merge-wait-7')).not.toBeInTheDocument()
  })

  it('shows the steps row with done, current and later steps', () => {
    renderCard(turn())
    const row = screen.getByTestId('merge-steps-7')
    expect(row).toHaveTextContent('Rebase')
    expect(row.querySelector('[data-step="rebase"]')).toHaveAttribute('data-status', 'done')
    expect(row.querySelector('[data-step="ci"]')).toHaveAttribute('data-status', 'current')
    expect(row.querySelector('[data-step="merge"]')).toHaveAttribute('data-status', 'todo')
    expect(row.querySelector('[data-step="deploy"]')).toBeNull()
  })

  it('a Prod verify board extends the row with Deploy and Verify, and a failed step is marked', () => {
    renderCard(turn({ merge_step: 'tests', merge_state: 'merge_failed', merge_detail: 'x' }), { prodVerify: true })
    const row = screen.getByTestId('merge-steps-7')
    expect(row.querySelector('[data-step="verify"]')).not.toBeNull()
    expect(row.querySelector('[data-step="tests"]')).toHaveAttribute('data-status', 'failed')
  })

  it('a waiting card shows its place in line, with the ETA once there are 3 turns', () => {
    const c = card(8, 'done', { run: finished(), merge_state: 'train', merge_step: 'queued', merge_line_pos: 2, merge_line_after: 330, merge_detail: 'In line, #2, after #330' })
    renderCard(c, { turnSeconds: [600, 600, 600] })
    expect(screen.getByTestId('merge-line-8')).toHaveTextContent('Queued · 2nd (after #330) · ~20m')
  })

  it('a stepped-aside card says why and that it tries again', () => {
    const c = card(8, 'done', { run: finished(), merge_state: 'merging', merge_step: 'stepped_aside', merge_line_pos: 2, merge_detail: 'Stepped aside: main moved' })
    renderCard(c)
    expect(screen.getByTestId('merge-line-8')).toHaveTextContent('Stepped aside: main moved; tries again at its turn')
  })
})

describe('merge badge on the card', () => {
  const badge = (n: number) => screen.getByTestId(`merge-state-${n}`)
  const base = { run: finished(), merge_line_pos: 1 as number | null }

  it('the card holding the turn says In progress with a spinner', () => {
    renderCard(card(7, 'done', { ...base, merge_state: 'merging', merge_step: 'tests' }))
    expect(badge(7)).toHaveTextContent('In progress')
    expect(badge(7).querySelector('.animate-spin')).not.toBeNull()
  })

  it('a waiting card says Queued · #k with no spinner and the position in its accessible name', () => {
    renderCard(card(8, 'done', { ...base, merge_state: 'merging', merge_step: 'queued', merge_line_pos: 2 }))
    expect(badge(8)).toHaveTextContent('Queued · #2')
    expect(badge(8).querySelector('.animate-spin')).toBeNull()
    expect(badge(8)).toHaveTextContent('Queued, number 2 in line')
  })

  it('a stacked card says Queued · after #N with no spinner', () => {
    renderCard(card(8, 'done', { ...base, merge_state: 'train', merge_step: 'queued', merge_line_pos: null, merge_detail: 'after #41, stacked' }))
    expect(badge(8)).toHaveTextContent('Queued · after #41')
    expect(badge(8).querySelector('.animate-spin')).toBeNull()
  })

  it.each([
    ['conflict', 'Conflict', false], ['checks', 'Checks not passing', false], ['sha_mismatch', 'Commit mismatch', false],
    ['base_red', 'Paused: main is red', false], ['pending', 'Waiting for CI', true], ['resolving', 'Resolving conflict', true],
    ['merge_failed', 'Merge failed', false],
  ] as const)('%s keeps its badge', (state, label, spins) => {
    renderCard(card(9, 'done', { run: finished(), merge_state: state }))
    expect(badge(9)).toHaveTextContent(label)
    expect(badge(9).querySelector('.animate-spin') !== null).toBe(spins)
  })
})

describe('the merge held for the owner (autonomy 3, #623)', () => {
  const held = (over: Partial<BoardCard> = {}) => card(7, 'done', {
    run: finished(), merge_state: 'needs_review', merge_detail: 'Waiting for your approval of 2 high-risk decisions', ...over,
  })

  it('says "Waiting for your approval" on the badge and in a line', () => {
    renderCard(held())
    expect(screen.getByTestId('merge-state-7')).toHaveTextContent('Waiting for your approval')
    expect(screen.getByTestId('decision-hold-7')).toHaveTextContent('Waiting for your approval of 2 high-risk decisions')
  })

  it('a plain needs-review card keeps its own badge and has no hold line', () => {
    renderCard(held({ merge_detail: 'Risk is high' }))
    expect(screen.getByTestId('merge-state-7')).not.toHaveTextContent('Waiting for your approval')
    expect(screen.queryByTestId('decision-hold-7')).not.toBeInTheDocument()
  })
})
