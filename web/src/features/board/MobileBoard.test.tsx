import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { card, makeBoard, run } from './fixtures'
import { groupCards } from './lib'
import { BoardCtx, type BoardCtxValue } from './context'
import { MobileBoard } from './MobileBoard'
import { EMPTY_FILTER } from './lib'

vi.mock('./BoardColumn', async (orig) => {
  const mod = await orig<typeof import('./BoardColumn')>()
  return { ...mod, BoardColumnView: () => <div /> }
})

function mount(board = makeBoard(), workflow = 'default') {
  return render(
    <BoardCtx.Provider value={{} as BoardCtxValue}>
      <MobileBoard repo="acme" workflow={workflow} board={board} byColumn={groupCards(board)} filter={EMPTY_FILTER} onFilter={() => {}} />
    </BoardCtx.Provider>,
  )
}

beforeEach(() => {
  window.sessionStorage.clear()
  Element.prototype.scrollIntoView = vi.fn()
  Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo
  globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
})

const selected = () => screen.getAllByRole('tab').find((t) => t.getAttribute('aria-selected') === 'true')?.getAttribute('data-testid')

describe('MobileBoard start column', () => {
  it('opens on the column that needs the owner', () => {
    mount()
    expect(selected()).toBe('chip-failed')
  })

  it('opens on the running column when nothing needs the owner', () => {
    const b = makeBoard()
    b.cards = [card(1, 'backlog'), card(2, 'node:coder', { run: run({ status: 'running' }) })]
    b.columns = b.columns.map((c) => ({ ...c, count: b.cards.filter((x) => x.column === c.id).length }))
    mount(b)
    expect(selected()).toBe('chip-node:coder')
  })

  it('dims a chip with no cards but keeps its accessible name with the count', () => {
    mount()
    const chip = screen.getByRole('tab', { name: 'Done, 1 card' })
    expect(chip).toBeInTheDocument()
    const empty = screen.getByRole('tab', { name: 'Planner, 0 cards' })
    // dimmed by its icon only: the label keeps the muted text colour at full strength (contrast)
    expect(empty.className).not.toContain('opacity-')
    expect(empty.querySelector('svg')?.getAttribute('class')).toContain('opacity-60')
    expect(empty).not.toBeDisabled()
  })

  it('keeps the column the user chose across a remount, per workflow', async () => {
    const first = mount()
    await userEvent.click(screen.getByTestId('chip-ready'))
    expect(selected()).toBe('chip-ready')
    first.unmount()
    mount()
    expect(selected()).toBe('chip-ready')
    document.body.innerHTML = ''
    mount(makeBoard(), 'other')
    expect(selected()).toBe('chip-failed')
  })
})
