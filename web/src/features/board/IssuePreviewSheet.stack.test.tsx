import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { IssueDetail } from '@/lib/api/types'
import { renderWithProviders } from '@/features/runs/testUtils'
import { BoardCtx, type BoardCtxValue } from './context'
import { umbrellaCard } from './fixtures'
import { IssuePreviewSheet } from './IssuePreviewSheet'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getIssue: vi.fn() } }
})
vi.mock('./NewTicketDialog', () => ({ NewTicketDialog: () => null }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function detail(over: Partial<IssueDetail> = {}): IssueDetail {
  return {
    number: 10, title: 'Umbrella: stacked work', body: 'All the parts', url: 'https://github.com/acme/widgets/issues/10', state: 'open', labels: [],
    author: 'octocat', assignees: [], created_at: '2026-11-18T10:00:00Z', updated_at: '2026-11-18T10:00:00Z', comments: [], runs: [],
    umbrella: true, stack_enabled: true, sub_tickets: umbrellaCard().sub_tickets, ...over,
  }
}

function setup(d: IssueDetail, canSend = true) {
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({
    matches: false, media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(),
  })) as unknown as typeof window.matchMedia
  m.getIssue.mockResolvedValue(d)
  const onSend = vi.fn()
  const ctx = { openIssue: vi.fn(), waitingForSlot: { '10': 1 } } as unknown as BoardCtxValue
  renderWithProviders(
    <BoardCtx.Provider value={ctx}>
      <IssuePreviewSheet number={d.number} open onOpenChange={vi.fn()} canSend={canSend} onSend={onSend} onOpenRun={vi.fn()} />
    </BoardCtx.Provider>,
  )
  return { onSend, ctx }
}

beforeEach(() => vi.resetAllMocks())

describe('the umbrella preview', () => {
  it('lists the sub-tickets and starts the stack with a one-line explanation', async () => {
    const { onSend, ctx } = setup(detail())
    expect(await screen.findByTestId('issue-sheet-stack')).toBeInTheDocument()
    expect(screen.getByText('1/3 merged')).toBeInTheDocument()
    expect(screen.getByText('1 waiting for a slot')).toBeInTheDocument()
    expect(screen.getByTestId('issue-sheet-stack-note')).toHaveTextContent('Starts 1 queued or waiting sub-ticket in order. Each stacks on the one it depends on')
    await userEvent.click(screen.getByTestId('sub-ticket-12'))
    expect(ctx.openIssue).toHaveBeenCalledWith(12)
    await userEvent.click(screen.getByRole('button', { name: /Start stack/ }))
    expect(onSend).toHaveBeenCalled()
  })

  it('says stacking is off for the umbrella', async () => {
    setup(detail({ stack_enabled: false, no_stack: true }))
    expect(await screen.findByTestId('issue-sheet-stack-note')).toHaveTextContent('Stacking is off for this umbrella')
    expect(screen.getByRole('button', { name: /Start stack/ })).toBeInTheDocument()
  })

  it('links a closed umbrella to its summary comment', async () => {
    setup(detail({ state: 'closed', summary_url: 'https://github.com/acme/widgets/issues/10#issuecomment-5' }), false)
    const link = await screen.findByTestId('issue-sheet-summary')
    expect(link).toHaveAttribute('href', 'https://github.com/acme/widgets/issues/10#issuecomment-5')
    expect(screen.queryByRole('button', { name: /Start stack/ })).not.toBeInTheDocument()
    expect(screen.queryByTestId('issue-sheet-stack-note')).not.toBeInTheDocument()
  })

  it('keeps "Send to Ready" for a plain issue', async () => {
    setup(detail({ umbrella: false, sub_tickets: [] }))
    expect(await screen.findByRole('button', { name: /Send to Ready/ })).toBeInTheDocument()
    expect(screen.queryByTestId('issue-sheet-stack')).not.toBeInTheDocument()
  })
})
