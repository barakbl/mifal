import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import type { ManagerEvent, ManagerProblem } from '@/lib/api/types'
import { IssueCardView } from './IssueCard'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column } from './fixtures'
import { noteFor } from './noteFor'
import { useManagerNotes } from './useManagerNotes'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: { getManagerStatus: vi.fn(), listManagerEvents: vi.fn(), listManagerProblems: vi.fn(), undoManagerEvent: vi.fn() },
  }
})
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const NOW = Date.parse('2026-12-05T12:00:00Z')
const minutesAgo = (n: number) => new Date(NOW - n * 60_000).toISOString()

const problem = (over: Partial<ManagerProblem> = {}): ManagerProblem => ({
  key: 'k1', kind: 'run_failed', ticket: 7, first_seen: minutesAgo(30), last_seen: minutesAgo(1), state: 'open', auto_actions: 0,
  last_decision_id: null, summary: 'Run failed on #7', link: '', ...over,
})
const action = (over: Partial<Omit<ManagerEvent, 'data'>> & { data?: Partial<ManagerEvent['data']> } = {}): ManagerEvent => ({
  id: 5, at: minutesAgo(2), kind: 'action', problem_key: 'k1', ticket: 7, text: 'Manager did: Resumed after usage limit.', link: '',
  ...over,
  data: { auto: true, label: 'Resumed after usage limit', undo: { undoable: true }, ...over.data },
})
const decision = (): ManagerEvent => ({
  id: 3, at: minutesAgo(10), kind: 'decision', problem_key: 'k1', ticket: 7, text: 'analysis', link: '',
  data: {
    recommended: 1,
    options: [{ action: 'resume', label: 'Resume' }, { action: 'send_back', label: 'Send back to Coder', why: '2 tests fail' }],
  },
})

describe('noteFor', () => {
  it('suggests the recommended option while a problem waits for the owner', () => {
    const waiting = problem({ state: 'waiting_owner', last_decision_id: 3 })
    expect(noteFor(7, [waiting], [decision()], NOW)).toMatchObject({
      text: 'Manager suggests: Send back to Coder (2 tests fail)', problemKey: 'k1', tone: 'suggests', undoId: null,
    })
  })

  it('says what the manager did in the last hour, with Undo', () => {
    const note = noteFor(7, [problem({ state: 'handling' })], [action()], NOW)
    expect(note).toMatchObject({ text: 'Manager: resumed after usage limit (2m ago)', tone: 'acted', undoId: 5 })
  })

  it('leaves out an action older than an hour or one that was undone, and has no Undo when it cannot be taken back', () => {
    expect(noteFor(7, [], [action({ at: minutesAgo(61) })], NOW)).toBeNull()
    expect(noteFor(7, [], [action({ data: { undone: 9 } })], NOW)).toBeNull()
    expect(noteFor(7, [], [action({ data: { undo: { undoable: false } } })], NOW)?.undoId).toBeNull()
  })

  it('says it is looking into an open problem, and nothing for another ticket or a resolved one', () => {
    expect(noteFor(7, [problem()], [], NOW)?.text).toBe('Manager: looking into it')
    expect(noteFor(8, [problem()], [], NOW)).toBeNull()
    expect(noteFor(7, [problem({ state: 'resolved' })], [], NOW)).toBeNull()
    expect(noteFor(7, [problem({ state: 'ignored' })], [], NOW)).toBeNull()
  })
})

function ctxWith(over: Partial<BoardCtxValue>): BoardCtxValue {
  return {
    workflow: 'default', columns: new Map(), actions: {}, openCard: vi.fn(), openRun: vi.fn(), openReview: vi.fn(), confirm: vi.fn(),
    dnd: false, runAction: vi.fn(), ...over,
  } as unknown as BoardCtxValue
}

function renderCard(ctx: BoardCtxValue) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter initialEntries={['/r/widgets']}>
          <Routes>
            <Route
              path="/r/:repo"
              element={<BoardCtx.Provider value={ctx}><IssueCardView card={card(7, 'backlog', { state: 'open' })} column={column('backlog', 'Backlog', 'backlog')} /></BoardCtx.Provider>}
            />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

describe('the manager note on a card', () => {
  it('shows the line, links to the problem in the log and calls Undo without opening the card', async () => {
    const undo = vi.fn()
    const openCard = vi.fn()
    const note = noteFor(7, [problem()], [action()], NOW)!
    renderCard(ctxWith({ managerNotes: new Map([[7, note]]), managerUndo: undo, openCard }))
    const el = screen.getByTestId('manager-note-7')
    expect(el).toHaveTextContent('Manager: resumed after usage limit (2m ago)')
    expect(el.querySelector('a')).toHaveAttribute('href', '/r/widgets/manager?problem=k1')
    await userEvent.click(screen.getByTestId('manager-note-undo-7'))
    expect(undo).toHaveBeenCalledWith(5)
    expect(openCard).not.toHaveBeenCalled()
  })

  it('asks first on a phone before it takes the action back', async () => {
    const original = window.matchMedia
    window.matchMedia = ((q: string) => ({
      matches: q === '(max-width: 767px)', media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
    })) as unknown as typeof window.matchMedia
    try {
      const undo = vi.fn()
      const note = noteFor(7, [problem()], [action()], NOW)!
      renderCard(ctxWith({ managerNotes: new Map([[7, note]]), managerUndo: undo }))
      await userEvent.click(screen.getByTestId('manager-note-undo-7'))
      expect(undo).not.toHaveBeenCalled()
      await userEvent.click(await screen.findByTestId('manager-note-undo-confirm-7'))
      expect(undo).toHaveBeenCalledWith(5)
    } finally {
      window.matchMedia = original
    }
  })

  it('disables Undo while that action is being taken back', () => {
    const note = noteFor(7, [problem()], [action()], NOW)!
    renderCard(ctxWith({ managerNotes: new Map([[7, note]]), managerUndo: vi.fn(), managerUndoing: 5 }))
    expect(screen.getByTestId('manager-note-undo-7')).toBeDisabled()
  })

  it('enables Undo when another action is the one in flight', () => {
    const note = noteFor(7, [problem()], [action()], NOW)!
    renderCard(ctxWith({ managerNotes: new Map([[7, note]]), managerUndo: vi.fn(), managerUndoing: 9 }))
    expect(screen.getByTestId('manager-note-undo-7')).toBeEnabled()
  })

  it('shows the Review text on a suggestion, with no Undo', () => {
    const waiting = problem({ state: 'waiting_owner', last_decision_id: 3 })
    const note = noteFor(7, [waiting], [decision()], NOW)!
    renderCard(ctxWith({ managerNotes: new Map([[7, note]]), managerUndo: vi.fn() }))
    expect(within(screen.getByTestId('manager-note-7')).getByText('Review')).toBeInTheDocument()
    expect(screen.queryByTestId('manager-note-undo-7')).not.toBeInTheDocument()
  })

  it('shows nothing for a card without a note, and no Undo for a suggestion', () => {
    renderCard(ctxWith({ managerNotes: new Map() }))
    expect(screen.queryByTestId('manager-note-7')).not.toBeInTheDocument()
  })
})

function Harness() {
  const { notes, undo } = useManagerNotes('widgets')
  const note = notes.get(7)
  return (
    <div>
      <span data-testid="line">{note?.text ?? 'none'}</span>
      {note?.undoId != null && <button onClick={() => undo(note.undoId!)}>undo it</button>}
    </div>
  )
}

function renderHarness() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Harness />
    </QueryClientProvider>,
  )
}

describe('useManagerNotes', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    m.getManagerStatus.mockResolvedValue({ enabled: true, paused: false })
    m.listManagerProblems.mockResolvedValue([problem({ state: 'handling' })])
    m.listManagerEvents.mockResolvedValue([action({ at: new Date(Date.now() - 120_000).toISOString() })])
    m.undoManagerEvent.mockResolvedValue({ ok: true, message: 'Undone' })
  })

  it('gives the note of an automatic action and undoes it through the API', async () => {
    renderHarness()
    await waitFor(() => expect(screen.getByTestId('line')).toHaveTextContent('Manager: resumed after usage limit (2m ago)'))
    await userEvent.click(screen.getByText('undo it'))
    await waitFor(() => expect(m.undoManagerEvent).toHaveBeenCalledWith('widgets', 5))
  })

  it('gives nothing while the manager is off, and does not ask for its log', async () => {
    m.getManagerStatus.mockResolvedValue({ enabled: false, paused: false })
    renderHarness()
    await waitFor(() => expect(m.getManagerStatus).toHaveBeenCalled())
    expect(screen.getByTestId('line')).toHaveTextContent('none')
    expect(m.listManagerEvents).not.toHaveBeenCalled()
  })
})
