import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { renderWithProviders } from '@/features/runs/testUtils'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column, run, subTicket, umbrellaCard } from './fixtures'
import { PausedPanel, SlotHint, StackProgress, StackTree, buildStackTree } from './stack'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { stackRetryBlocker: vi.fn(), stackUnstack: vi.fn(), stackCancel: vi.fn(), holdResume: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function stubMedia(mobile: boolean) {
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({
    matches: mobile && q === '(max-width: 767px)', media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(),
  })) as unknown as typeof window.matchMedia
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMedia(false)
})

const chain = umbrellaCard().sub_tickets!

describe('the stack tree', () => {
  it('nests each sub-ticket under the one it is blocked by, in order', () => {
    const roots = buildStackTree(chain)
    expect(roots.map((r) => r.ticket.number)).toEqual([11])
    expect(roots[0].children.map((c) => c.ticket.number)).toEqual([12])
    expect(roots[0].children[0].children.map((c) => c.ticket.number)).toEqual([13])
  })

  it('keeps independent sub-tickets as roots and survives a blocker loop', () => {
    const flat = buildStackTree([subTicket(1, 'queued'), subTicket(2, 'queued')])
    expect(flat.map((r) => r.ticket.number)).toEqual([1, 2])
    const loop = buildStackTree([subTicket(1, 'queued', { blocked_by: [2] }), subTicket(2, 'queued', { blocked_by: [1] })])
    expect(loop.map((r) => r.ticket.number)).toEqual([1, 2])
  })

  it('shows every state as text next to its icon and opens the preview on click', async () => {
    const onOpen = vi.fn()
    renderWithProviders(<StackTree subTickets={chain} onOpen={onOpen} />)
    const tree = screen.getByTestId('stack-tree')
    expect(tree).toHaveAttribute('data-layout', 'tree')
    expect(within(screen.getByTestId('sub-ticket-11')).getByText('Merged')).toBeInTheDocument()
    expect(within(screen.getByTestId('sub-ticket-12')).getByText('In review')).toBeInTheDocument()
    expect(within(screen.getByTestId('sub-ticket-13')).getByText('Waiting for blocker')).toBeInTheDocument()
    // #12 lives inside #11's list item: the tree nests
    expect(screen.getByTestId('sub-ticket-11').closest('li')).toContainElement(screen.getByTestId('sub-ticket-12'))
    await userEvent.click(screen.getByTestId('sub-ticket-12'))
    expect(onOpen).toHaveBeenCalledWith(12)
  })

  it('collapses to a flat list with indents on mobile', () => {
    stubMedia(true)
    renderWithProviders(<StackTree subTickets={chain} onOpen={vi.fn()} />)
    expect(screen.getByTestId('stack-tree')).toHaveAttribute('data-layout', 'list')
    expect(['11', '12', '13'].map((n) => screen.getByTestId(`sub-ticket-${n}`).dataset.depth)).toEqual(['0', '1', '2'])
    expect(screen.getByTestId('sub-ticket-13').closest('li')).toHaveStyle({ paddingLeft: '24px' })
  })

  it('says who each nested row is stacked on, on a phone and on a desktop, and nothing for a root', () => {
    for (const mobile of [true, false]) {
      stubMedia(mobile)
      const { unmount } = renderWithProviders(<StackTree subTickets={chain} onOpen={vi.fn()} />)
      expect(screen.getByTestId('sub-ticket-11')).not.toHaveTextContent('stacked on')
      expect(screen.getByTestId('sub-ticket-12')).toHaveTextContent('stacked on #11')
      expect(screen.getByTestId('sub-ticket-13')).toHaveTextContent('stacked on #12')
      unmount()
    }
  })
})

describe('progress and the slot hint', () => {
  it('shows "1/3 merged" with a progress bar', () => {
    renderWithProviders(<StackProgress subTickets={chain} />)
    expect(screen.getByText('1/3 merged')).toBeInTheDocument()
    const bar = screen.getByRole('progressbar')
    expect(bar).toHaveAttribute('aria-valuenow', '1')
    expect(bar).toHaveAttribute('aria-valuemax', '3')
  })

  it('says how many wait for a slot and links to the concurrency setting', () => {
    renderWithProviders(<SlotHint count={2} />)
    expect(screen.getByText('2 waiting for a slot')).toBeInTheDocument()
    expect(screen.getByTestId('slot-hint-link')).toHaveAttribute('href', '/r/test/settings#row-max-concurrent')
  })

  it('is hidden at zero', () => {
    renderWithProviders(<SlotHint count={0} />)
    expect(screen.queryByTestId('slot-hint')).not.toBeInTheDocument()
  })
})

describe('the paused stack', () => {
  const hold = { blocker: 11, reason: 'Blocker #11 failed', since: '2026-11-18T12:00:00Z' }

  it('shows the reason and calls the three endpoints with the held sub-ticket', async () => {
    m.stackRetryBlocker.mockResolvedValue({})
    m.stackUnstack.mockResolvedValue({})
    m.stackCancel.mockResolvedValue([])
    renderWithProviders(<PausedPanel hold={hold} held={12} />)
    expect(screen.getByTestId('stack-paused-reason')).toHaveTextContent('Blocker #11 failed')
    await userEvent.click(screen.getByTestId('stack-retry-blocker'))
    await waitFor(() => expect(m.stackRetryBlocker).toHaveBeenCalledWith('test', 12))
    // rebase changes the base branch, so it asks first
    await userEvent.click(screen.getByTestId('stack-unstack'))
    expect(m.stackUnstack).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByTestId('stack-unstack-confirm'))
    await waitFor(() => expect(m.stackUnstack).toHaveBeenCalledWith('test', 12))
    // cancel asks first
    await userEvent.click(screen.getByTestId('stack-cancel'))
    expect(m.stackCancel).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByTestId('stack-cancel-confirm'))
    await waitFor(() => expect(m.stackCancel).toHaveBeenCalledWith('test', 12))
  })

  it('keeps the stack when the cancel confirmation is dismissed', async () => {
    renderWithProviders(<PausedPanel hold={hold} held={12} />)
    await userEvent.click(screen.getByTestId('stack-cancel'))
    await userEvent.click(await screen.findByRole('button', { name: 'Keep the stack' }))
    expect(m.stackCancel).not.toHaveBeenCalled()
  })

  it('moves rebase and cancel into the overflow menu on mobile', async () => {
    stubMedia(true)
    m.stackUnstack.mockResolvedValue({})
    renderWithProviders(<PausedPanel hold={hold} held={12} />)
    expect(screen.getByTestId('stack-retry-blocker')).toBeInTheDocument()
    expect(screen.queryByTestId('stack-unstack')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('stack-more'))
    await userEvent.click(await screen.findByTestId('stack-unstack'))
    expect(m.stackUnstack).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByTestId('stack-unstack-confirm'))
    await waitFor(() => expect(m.stackUnstack).toHaveBeenCalledWith('test', 12))
  })
})

function renderCard(c: ReturnType<typeof card>, ctxOver: Partial<BoardCtxValue> = {}) {
  const ctx = {
    workflow: 'default', columns: new Map(), actions: {}, openCard: vi.fn(), openRun: vi.fn(), openReview: vi.fn(), confirm: vi.fn(),
    dnd: false, runAction: vi.fn(), openIssue: vi.fn(), ...ctxOver,
  } as unknown as BoardCtxValue
  renderWithProviders(
    <BoardCtx.Provider value={ctx}>
      <IssueCardView card={c} column={column('node:coder', 'Coder', 'node', 'agent')} />
    </BoardCtx.Provider>,
  )
  return ctx
}

describe('cards', () => {
  it('an umbrella card lists its sub-tickets, progress and slot hint, and opens a preview on click', async () => {
    const ctx = renderCard(umbrellaCard(), { waitingForSlot: { '10': 2 } })
    expect(screen.getByTestId('umbrella-10')).toHaveTextContent('Tracking 1/3')
    expect(screen.getByText('1/3 merged')).toBeInTheDocument()
    expect(screen.getByText('2 waiting for a slot')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('sub-ticket-13'))
    expect(ctx.openIssue).toHaveBeenCalledWith(13)
    expect(screen.queryByTestId('stack-paused')).not.toBeInTheDocument()
  })

  it('a paused umbrella card shows the reason and the actions', () => {
    const hold = { blocker: 11, reason: 'Blocker #11 failed', since: '2026-11-18T12:00:00Z' }
    const c = umbrellaCard({
      stack_hold: hold,
      sub_tickets: [subTicket(11, 'paused'), subTicket(12, 'paused', { blocked_by: [11], stack_on: 11, stack_hold: hold })],
    })
    renderCard(c)
    expect(screen.getByTestId('stack-paused-reason')).toHaveTextContent('Blocker #11 failed')
    expect(screen.getByTestId('stack-cancel')).toBeInTheDocument()
  })

  it('shows "on #N" for a stacked run, linked to the blocker, instead of "Blocked by"', () => {
    const blocker = { repo: 'acme/widgets', number: 11, state: 'open' as const, url: 'https://github.com/acme/widgets/issues/11', title: 'Part 11' }
    const c = card(12, 'node:coder', { blocked_by: [blocker], run: run({ ticket: '12', stack_on: 11 }) })
    renderCard(c)
    const badge = screen.getByRole('link', { name: 'Stacked on #11' })
    expect(badge).toHaveTextContent('on #11')
    expect(badge).toHaveAttribute('href', 'https://github.com/acme/widgets/issues/11')
    expect(screen.queryByTestId('blocked-by-12')).not.toBeInTheDocument()
  })

  it('still shows "Blocked by" for a run that is not stacked', () => {
    const blocker = { repo: 'acme/widgets', number: 11, state: 'open' as const, url: 'https://github.com/acme/widgets/issues/11', title: 'Part 11' }
    renderCard(card(12, 'ready', { blocked_by: [blocker], blocked_waiting: true }))
    expect(screen.getByTestId('blocked-by-12')).toBeInTheDocument()
    expect(screen.queryByTestId('stack-on-12')).not.toBeInTheDocument()
  })

  it('a sub-ticket the inspector suggests pausing says so and links to the umbrella run (#829)', () => {
    renderCard(card(12, 'node:coder', { inspector_suggestion: { kind: 'pause', umbrella: 10, key: 'inspector:10:pause:12:ab', link: '/r/widgets/runs/10/1' } }))
    const badge = screen.getByTestId('inspector-suggestion-12')
    expect(badge).toHaveTextContent('Inspector suggests pause')
    expect(within(badge).getByRole('link')).toHaveAttribute('href', '/r/widgets/runs/10/1')
  })

  it('says re-plan for a re-plan suggestion', () => {
    renderCard(card(12, 'node:coder', { inspector_suggestion: { kind: 'replan', umbrella: 10, key: 'k', link: '/r/widgets/runs/10/1' } }))
    expect(screen.getByTestId('inspector-suggestion-12')).toHaveTextContent('Inspector suggests re-plan')
  })

  it('a run the inspector paused shows the reason and Resume, not the stack panel (#829)', async () => {
    m.holdResume.mockResolvedValue({})
    const hold = { kind: 'inspector' as const, blocker: 0, reason: 'its plan builds on a changed file', since: '2026-11-18T12:00:00Z', umbrella: 10 }
    renderCard(card(12, 'node:coder', { run: run({ ticket: '12', stack_hold: hold }) }))
    expect(screen.getByTestId('inspector-hold-text')).toHaveTextContent('Paused by the umbrella inspector: its plan builds on a changed file')
    expect(screen.queryByTestId('stack-paused')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('inspector-hold-resume'))
    await waitFor(() => expect(m.holdResume).toHaveBeenCalledWith(expect.anything(), 12))
  })

  it('an umbrella card does not call an inspector pause a paused stack', () => {
    const hold = { kind: 'inspector' as const, blocker: 0, reason: 'x', since: '2026-11-18T12:00:00Z', umbrella: 10 }
    renderCard(umbrellaCard({ sub_tickets: [subTicket(11, 'paused', { stack_hold: hold })], stack_hold: hold }))
    expect(screen.queryByTestId('stack-paused')).not.toBeInTheDocument()
  })
})

describe('a lane that waits for another lane (#1584)', () => {
  const hold = { kind: 'lane' as const, blocker: 124, reason: 'Waits for lane #124: both change web/src/post.css', since: '2026-12-30T12:00:00Z', umbrella: 10 }

  it('shows the reason in one line on its own card, with no button', () => {
    renderCard(card(125, 'node:coder', { run: run({ ticket: '125', stack_hold: hold }) }))
    expect(screen.getByTestId('lane-hold-text')).toHaveTextContent('Waits for lane #124: both change web/src/post.css')
    expect(screen.queryByTestId('stack-paused')).not.toBeInTheDocument()
    expect(screen.queryByTestId('inspector-hold-text')).not.toBeInTheDocument()
    expect(within(screen.getByTestId('lane-hold-125')).queryByRole('button')).toBeNull()
  })

  it('offers no Retry, Unstack or Cancel on the umbrella card: there is nothing to retry', () => {
    renderCard(umbrellaCard({ sub_tickets: [subTicket(11, 'paused', { stack_hold: hold })], stack_hold: hold }))
    expect(screen.queryByTestId('stack-paused')).not.toBeInTheDocument()
  })
})

describe('a step of a lane (#1582)', () => {
  it('has the chip "In a lane" in the stack of the umbrella', () => {
    renderWithProviders(<StackTree subTickets={[subTicket(72, 'in_lane'), subTicket(123, 'coding')]} onOpen={vi.fn()} />)
    expect(screen.getByTestId('stack-chip-in_lane')).toHaveTextContent('In a lane')
    expect(screen.getByTestId('stack-chip-coding')).toBeInTheDocument()
  })
})
