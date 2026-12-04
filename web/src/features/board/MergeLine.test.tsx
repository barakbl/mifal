import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { TooltipProvider } from '@/components/ui/tooltip'
import { CardMenu } from './CardMenu'
import { BoardCtx, type BoardCtxValue } from './context'
import { card, column } from './fixtures'

vi.mock('@/lib/api/client', async (orig) => ({ ...(await orig<typeof import('@/lib/api/client')>()), api: {} }))

function open(moves: { up: boolean; down: boolean; top: boolean }) {
  const runAction = vi.fn()
  const ctx = { workflow: 'default', columns: new Map(), actions: {}, runAction, merge: true, lineMoves: () => moves } as unknown as BoardCtxValue
  const c = card(13, 'done', { merge_group: 'line', merge_line_pos: 4, merge_state: 'train' })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter>
          <BoardCtx.Provider value={ctx}>
            <CardMenu card={c} column={column('done', 'Merge', 'done')} />
          </BoardCtx.Provider>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return runAction
}

describe('moving a card of the merge line from its menu', () => {
  it('offers Move up, Move down and Move to top of line', async () => {
    const runAction = open({ up: true, down: true, top: true })
    await userEvent.click(screen.getByTestId('card-menu-13'))
    expect(await screen.findByTestId('action-move_up')).toHaveTextContent('Move up')
    expect(screen.getByTestId('action-move_down')).toHaveTextContent('Move down')
    expect(screen.getByTestId('action-move_top')).toHaveTextContent('Move to top of line')
    await userEvent.click(screen.getByTestId('action-move_top'))
    expect(runAction).toHaveBeenCalledWith('move_top', 13)
  })

  it('disables a move the card cannot make', async () => {
    const runAction = open({ up: false, down: true, top: false })
    await userEvent.click(screen.getByTestId('card-menu-13'))
    expect(await screen.findByTestId('action-move_up')).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByTestId('action-move_top')).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(screen.getByTestId('action-move_down'))
    expect(runAction).toHaveBeenCalledWith('move_down', 13)
  })
})
