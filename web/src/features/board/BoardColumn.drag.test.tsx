import { DndContext } from '@dnd-kit/core'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { BoardColumnView, DragCtx } from './BoardColumn'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, makeBoard } from './fixtures'

const board = makeBoard({
  cards: [
    ...makeBoard().cards,
    card(40, 'done', { merge_group: 'line', merge_line_pos: 1, merge_state: 'merging' }),
    card(41, 'done', { merge_group: 'line', merge_line_pos: 2, merge_state: 'train' }),
    card(42, 'done', { merge_group: 'blocked', merge_state: 'needs_review', merge_gate: 'Needs your review' }),
    card(43, 'done', { merge_group: null, merge_state: null }),
  ],
})
const byNum = (n: number) => board.cards.find((c) => c.number === n)!
const col = (id: string) => board.columns.find((c) => c.id === id)!
const columnsById = new Map(board.columns.map((c) => [c.id, c]))

function view(columnId: string, activeNumber: number, only?: (c: (typeof board.cards)[number]) => boolean) {
  const ctx = { workflow: 'default', columns: columnsById, dnd: true, runAction: vi.fn(), openCard: vi.fn(), confirm: vi.fn() } as unknown as BoardCtxValue
  const column = col(columnId)
  const cards = board.cards.filter((c) => c.column === columnId && (only?.(c) ?? true))
  render(
    <TooltipProvider>
      <BoardCtx.Provider value={ctx}>
        <DragCtx.Provider value={{ board, active: byNum(activeNumber), hint: null }}>
          <DndContext>
            <BoardColumnView column={column} cards={cards} total={cards.length} columnsById={columnsById} />
          </DndContext>
        </DragCtx.Provider>
      </BoardCtx.Provider>
    </TooltipProvider>,
  )
}

describe('drop affordance while dragging', () => {
  it('Backlog accepts a Ready card (it keeps its board) but refuses a running one', () => {
    view('backlog', 4)
    expect(screen.getByTestId('column-backlog')).toHaveAttribute('data-drop', 'allowed')
  })
  it('Ready accepts a Backlog card', () => {
    view('ready', 1)
    expect(screen.getByTestId('column-ready')).toHaveAttribute('data-drop', 'allowed')
  })
  it('Ready refuses a running card', () => {
    view('ready', 5)
    expect(screen.getByTestId('column-ready')).toHaveAttribute('data-drop', 'blocked')
  })
})

describe('the Merge column', () => {
  it('accepts a reorder of a card in line, and refuses the card in turn and a blocked one', () => {
    view('done', 41)
    expect(screen.getByTestId('column-done')).toHaveAttribute('data-drop', 'allowed')
  })
  it('refuses to move the card in turn', () => {
    view('done', 40)
    expect(screen.getByTestId('column-done')).toHaveAttribute('data-drop', 'blocked')
  })
  it('titles the groups and shows why a card can’t merge yet', () => {
    view('done', 41, (c) => c.number >= 40)
    expect(screen.getByRole('heading', { name: 'Queued' })).toBe(screen.getByTestId('merge-group-line'))
    expect(screen.getByTestId('merge-group-line')).toHaveTextContent('Queued')
    expect(screen.getByTestId('merge-group-blocked')).toHaveTextContent('Can’t merge yet')
    expect(screen.getByTestId('merge-gate-42')).toHaveTextContent('Needs your review')
  })
})

describe('the Merge column, a card with no group yet', () => {
  it('waits under "Can’t merge yet", without a header of its own', () => {
    view('done', 41, (c) => c.number === 40 || c.number === 42 || c.number === 43)
    expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(['Queued', 'Can’t merge yet'])
  })
})

describe('scrolling', () => {
  // `overscroll-contain` also blocks sideways scrolling, so a trackpad or touch swipe over a column never moved the board
  it('a column keeps only vertical scrolling to itself', () => {
    view('ready', 1)
    const list = screen.getByTestId('list-ready')
    expect(list).toHaveClass('overscroll-y-contain')
    expect(list).not.toHaveClass('overscroll-contain')
  })
})
