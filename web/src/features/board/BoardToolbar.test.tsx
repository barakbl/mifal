import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { BoardToolbar } from './BoardToolbar'
import { makeBoard } from './fixtures'

vi.mock('./ManagerControl', () => ({ ManagerControl: () => <button type="button" data-testid="manager-pause">Pause manager</button> }))
vi.mock('./prodVerify', () => ({ ProdVerifyControl: () => null }))
vi.mock('./MergeDialog', () => ({ MergeDialog: () => null }))
vi.mock('@/features/autonomy/AutonomyDefaultControl', () => ({ AutonomyDefaultControl: () => <button type="button" data-testid="autonomy-default">Autonomy</button> }))
vi.mock('@/features/triage/hooks', () => ({ useTriageCount: () => 3 }))
vi.mock('@/hooks/use-runtime', () => ({ useSyncNow: () => ({ isPending: false, mutate: vi.fn() }) }))

function setup() {
  return render(
    <TooltipProvider>
      <MemoryRouter initialEntries={['/r/test/w/default']}>
        <Routes>
          <Route
            path="/r/:repo/w/:workflow"
            element={
              <>
                <button type="button" data-testid="outside">outside</button>
                <BoardToolbar board={{ ...makeBoard(), merge_enabled: true }} />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </TooltipProvider>,
  )
}

describe('BoardToolbar on a phone', () => {
  it('keeps the manager control outside the More row', () => {
    setup()
    expect(screen.getByTestId('board-toolbar-more')).not.toContainElement(screen.getByTestId('manager-pause'))
  })

  it('shows a short Triage label beside the icon', () => {
    setup()
    const link = screen.getByTestId('board-triage')
    expect(link).toHaveAccessibleName('3 to triage')
    expect(Array.from(link.querySelectorAll('[aria-hidden="true"]')).some((el) => el.textContent === 'Triage')).toBe(true)
  })

  it('labels the controls of the opened More row and divides it from the toolbar', async () => {
    setup()
    await userEvent.click(screen.getByTestId('board-more'))
    const row = screen.getByTestId('board-toolbar-more')
    expect(row.className).toContain('compact-bar:border-t')
    expect(screen.getByTestId('more-label-autonomy')).toHaveTextContent('Autonomy')
    expect(screen.getByTestId('board-merge')).toHaveTextContent('Merge')
    expect(screen.getByTestId('board-sync')).toHaveTextContent('Sync')
  })

  it('keeps the phone layout up to 1100 px on touch (compact-bar), and the desktop one only when wide (#1375)', () => {
    setup()
    const row = screen.getByTestId('board-toolbar-more')
    expect(row.className).toContain('wide-bar:contents')
    expect(screen.getByTestId('board-more').className).toContain('wide-bar:hidden')
    expect(screen.getByTestId('board-toolbar').className).toContain('compact-bar:flex-wrap')
    // no md-based class is left in the toolbar: it would split the layout at 768 px again
    expect(screen.getByTestId('board-toolbar').outerHTML).not.toMatch(/(?:max-)?md:(?:hidden|contents|inline|flex|h-)/)
  })

  it('moves focus into the row when it opens', async () => {
    setup()
    await userEvent.click(screen.getByTestId('board-more'))
    expect(screen.getByTestId('autonomy-default')).toHaveFocus()
  })

  it('closes on Escape and gives focus back to the More button', async () => {
    setup()
    const more = screen.getByTestId('board-more')
    await userEvent.click(more)
    expect(more).toHaveAttribute('aria-expanded', 'true')
    await userEvent.keyboard('{Escape}')
    expect(more).toHaveAttribute('aria-expanded', 'false')
    expect(more).toHaveFocus()
  })

  it('closes on a tap outside, and not on a tap inside the row', async () => {
    setup()
    const more = screen.getByTestId('board-more')
    await userEvent.click(more)
    await userEvent.click(screen.getByTestId('board-sync'))
    expect(more).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(screen.getByTestId('outside'))
    expect(more).toHaveAttribute('aria-expanded', 'false')
  })
})
