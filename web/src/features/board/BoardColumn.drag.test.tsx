import { DndContext } from '@dnd-kit/core'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { BoardColumnView, DragCtx } from './BoardColumn'
import { BoardCtx, type BoardCtxValue } from './context'
import { makeBoard } from './fixtures'

const board = makeBoard()
const byNum = (n: number) => board.cards.find((c) => c.number === n)!
const col = (id: string) => board.columns.find((c) => c.id === id)!
const columnsById = new Map(board.columns.map((c) => [c.id, c]))

function view(columnId: string, activeNumber: number) {
  const ctx = { workflow: 'default', columns: columnsById, dnd: true, runAction: vi.fn(), openCard: vi.fn(), confirm: vi.fn() } as unknown as BoardCtxValue
  const column = col(columnId)
  const cards = board.cards.filter((c) => c.column === columnId)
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
  it('Backlog shows no drop highlight, even for a running card', () => {
    view('backlog', 5)
    expect(screen.getByTestId('column-backlog')).not.toHaveAttribute('data-drop')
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

describe('scrolling', () => {
  // `overscroll-contain` also blocks sideways scrolling, so a trackpad or touch swipe over a column never moved the board
  it('a column keeps only vertical scrolling to itself', () => {
    view('ready', 1)
    const list = screen.getByTestId('list-ready')
    expect(list).toHaveClass('overscroll-y-contain')
    expect(list).not.toHaveClass('overscroll-contain')
  })
})
