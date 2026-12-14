import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import type { BlockerRef, Board } from '@/lib/api/types'
import { REPOS } from '@/test/repos'
import BoardPage from './BoardPage'
import { makeBoard } from './fixtures'
import { blockerLabel } from './lib'
import { installMemoryStorage } from '@/features/review/testStorage'

vi.mock('@/features/runs/RunSheet', () => ({
  RunSheet: ({ ticket, seq }: { ticket: string; seq: number }) => <div data-testid="run-sheet">{ticket}/{seq}</div>,
}))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getWorkflowBoard: vi.fn(), getRuntime: vi.fn(), moveIssue: vi.fn(), cancelIssue: vi.fn(), retryIssue: vi.fn(), getIssue: vi.fn(),
      listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(), listRuns: vi.fn(), listRepos: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const blocker = (number: number, repo = 'acme/widgets'): BlockerRef => ({
  repo, number, state: 'open', url: `https://github.com/${repo}/issues/${number}`, title: `Blocker ${number}`,
})

const wfSummary = (id: string) => ({
  meta: { id, name: 'Development', description: 'd', type: 'dev', created_at: '2026-11-01T00:00:00Z', active_version: 1, filter_labels: [] },
  latest_version: 1, has_draft: false, draft_updated_at: null, node_count: 4, issues: [],
  counts: { workflow: id, name: id, type: 'dev', active_version: 1, backlog: 0, ready: 0, running: 0, failed: 0, in_review: 0, review: 0, done: 0 },
})
const TYPES = [{ id: 'dev', name: 'Development', icon: 'code', color: 'blue', builtin: true, has_template: true, template_count: 1 }]

function boardWithBlockers(): Board {
  const b = makeBoard()
  const cards = b.cards.map((c) => {
    if (c.number === 3) return { ...c, blocked_by: [blocker(12), blocker(3, 'owner/repo')], blocked_waiting: true }
    if (c.number === 1) return { ...c, blocked_by: [blocker(2)], dependency_loop: true }
    if (c.number === 2) return { ...c, blocked_by: [blocker(1)], dependency_loop: true }
    return c
  })
  return { ...b, cards }
}

function setup(board: Board) {
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({
    matches: false, media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(),
  })) as unknown as typeof window.matchMedia
  Element.prototype.scrollIntoView = vi.fn()
  Element.prototype.scrollTo = vi.fn()
  window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  m.getWorkflowBoard.mockResolvedValue(board)
  m.getRuntime.mockResolvedValue(board.runtime)
  m.listWorkflows.mockResolvedValue([wfSummary('default')])
  m.listWorkflowTypes.mockResolvedValue(TYPES)
  m.listRuns.mockResolvedValue([])
  m.listRepos.mockResolvedValue(REPOS)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={['/r/test/w/default']}>
            <Routes><Route path="/r/:repo/w/:workflow" element={<BoardPage />} /></Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  installMemoryStorage()
})

describe('blockerLabel', () => {
  it('same repo is #n, other repos are owner/repo#n', () => {
    expect(blockerLabel(blocker(12), 'acme/widgets')).toBe('#12')
    expect(blockerLabel(blocker(12), 'ACME/Widgets')).toBe('#12')
    expect(blockerLabel(blocker(3, 'owner/repo'), 'acme/widgets')).toBe('owner/repo#3')
    expect(blockerLabel(blocker(3), null)).toBe('acme/widgets#3')
  })
})

describe('Dependencies on the board', () => {
  it('shows a Blocked by chip whose references link to the issues', async () => {
    setup(boardWithBlockers())
    const chip = within(await screen.findByTestId('blocked-by-3'))
    expect(chip.getByText('Blocked by')).toBeInTheDocument()
    const same = chip.getByRole('link', { name: /#12/ })
    expect(same).toHaveAttribute('href', 'https://github.com/acme/widgets/issues/12')
    expect(same).toHaveAttribute('target', '_blank')
    const other = chip.getByRole('link', { name: /owner\/repo#3/ })
    expect(other).toHaveAttribute('href', 'https://github.com/owner/repo/issues/3')
    expect(screen.queryByTestId('blocked-by-4')).not.toBeInTheDocument()
  })

  it('a held-back Ready card says it waits on its blockers instead of Queued', async () => {
    setup(boardWithBlockers())
    const card = within(await screen.findByTestId('card-3'))
    expect(card.getByTestId('waiting-blockers-3')).toHaveTextContent('Waiting on blockers')
    expect(card.queryByText('Queued')).not.toBeInTheDocument()
  })

  it('flags both cards of a dependency loop', async () => {
    setup(boardWithBlockers())
    expect(await screen.findByTestId('dependency-loop-1')).toHaveTextContent('dependency loop')
    expect(screen.getByTestId('dependency-loop-2')).toBeInTheDocument()
    expect(screen.queryByTestId('dependency-loop-3')).not.toBeInTheDocument()
  })
})

describe('Overlap badge on the board', () => {
  it('shows "overlaps #N" on the cards that overlap another open ticket', async () => {
    const b = makeBoard()
    const cards = b.cards.map((c) => (c.number === 1 ? { ...c, overlaps: [2, 5] } : c.number === 2 ? { ...c, overlaps: [1] } : c))
    setup({ ...b, cards })
    expect(await screen.findByTestId('overlap-1')).toHaveTextContent('overlaps #2, #5')
    expect(screen.getByTestId('overlap-2')).toHaveTextContent('overlaps #1')
    expect(screen.queryByTestId('overlap-3')).not.toBeInTheDocument()
  })
})
