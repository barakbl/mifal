import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import type { ScreensState, ScreenStatus } from '@/lib/api/types'
import { ScreensList } from './ScreensList'

const row = (over: Partial<ScreenStatus>): ScreenStatus => ({
  screen: 'Main screen', status: 'not reviewed', reason: '', version: '', open_items: 0,
  states: [
    { state: 'Empty', file: 'main-screen--empty.png', reached: true, override: '' },
    { state: 'Error', file: 'main-screen--error.png', reached: true, override: '' },
  ], ...over,
})

function show(screens: ScreenStatus[], over: Partial<Parameters<typeof ScreensList>[0]> = {}) {
  const state: ScreensState = { screens, version: 'v2' }
  const onApprove = vi.fn()
  const onReopen = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/r/repo']}>
        <Routes>
          <Route path="/r/:repo" element={
            <ScreensList
              number={9} option="a" version="v2" state={state} loading={false} editable busy={false} onApprove={onApprove} onReopen={onReopen}
              {...over}
            />
          } />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { onApprove, onReopen }
}

describe('ScreensList', () => {
  it('shows each screen with its status and the reason it was reopened', () => {
    show([
      row({ screen: 'A', status: 'approved', version: 'v2' }),
      row({ screen: 'B', status: 'has open items', reason: 'changed by v2: p3 Make the heading bigger' }),
      row({ screen: 'C', status: 'not needed', reason: 'a plain page' }),
      row({ screen: 'D' }),
    ])
    const rows = screen.getAllByTestId('screen-row')
    expect(rows.map((r) => r.getAttribute('data-status'))).toEqual(['approved', 'has open items', 'not needed', 'not reviewed'])
    expect(screen.getByTestId('screens-count')).toHaveTextContent('2 of 4 approved')
    expect(within(rows[1]).getByTestId('screen-reason')).toHaveTextContent('changed by v2: p3 Make the heading bigger')
    expect(within(rows[0]).getByTestId('screen-reopen')).toBeEnabled()
    expect(within(rows[2]).queryByRole('button')).toBeNull() // not needed: nothing to approve or reopen
  })

  it('approves from a dialog that shows every state at 360 px and desktop first', async () => {
    const { onApprove } = show([row({})])
    await userEvent.click(screen.getByTestId('screen-approve'))
    const dialog = screen.getByTestId('approve-dialog')
    expect(within(dialog).getAllByTestId('approve-state')).toHaveLength(2)
    expect(within(dialog).getAllByRole('img')).toHaveLength(4) // two states x (360, desktop)
    expect(onApprove).not.toHaveBeenCalled()
    await userEvent.click(within(dialog).getByTestId('approve-confirm'))
    expect(onApprove).toHaveBeenCalledWith('Main screen')
  })

  it('cannot approve a state that has no screenshot until it is marked not needed', async () => {
    show([row({ states: [{ state: 'Error', file: 'e.png', reached: false, override: '' }] })], { onOverride: vi.fn() })
    await userEvent.click(screen.getByTestId('screen-approve'))
    expect(screen.getByTestId('approve-confirm')).toBeDisabled()
    expect(screen.getByRole('alert')).toHaveTextContent('No screenshot of Error')
  })

  it('reopens an approved screen', async () => {
    const { onReopen } = show([row({ status: 'approved', version: 'v1' })])
    await userEvent.click(screen.getByTestId('screen-reopen'))
    expect(onReopen).toHaveBeenCalledWith('Main screen')
  })
})
