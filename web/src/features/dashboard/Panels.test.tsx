import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeAttention, makeItem } from '@/features/inbox/fixtures'
import { renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { ActivityPanel, dayDescription } from './ActivityPanel'
import { FailuresPanel } from './FailuresPanel'
import { makeDashboard } from './fixtures'
import { SpendPanel, splitBoardKey } from './SpendPanel'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn() } }
})
const getAttention = api.getAttention as unknown as ReturnType<typeof vi.fn>

const d = makeDashboard()

describe('ActivityPanel', () => {
  it('describes a bar with the exact numbers and zooms on click', async () => {
    const onZoomDay = vi.fn()
    render(<ActivityPanel series={d.series} onZoomDay={onZoomDay} />)
    const bars = screen.getAllByTestId('day-bar')
    expect(bars).toHaveLength(2)
    expect(bars[1]).toHaveAccessibleName(/4 runs \(3 succeeded, 1 failed, 0 cancelled, 0 still running\), \$5\.00/)
    await userEvent.click(bars[1])
    expect(onZoomDay).toHaveBeenCalledWith('2026-03-02')
  })

  it('scales bars to the busiest day and shows a tooltip with the numbers on hover', async () => {
    render(<ActivityPanel series={d.series} onZoomDay={() => {}} />)
    const bars = screen.getAllByTestId('day-bar')
    // the top is 4 (a multiple of 4) -> full and half height
    expect((bars[1].firstElementChild as HTMLElement).style.height).toBe('100%')
    expect((bars[0].firstElementChild as HTMLElement).style.height).toBe('50%')
    await userEvent.hover(bars[1])
    expect(screen.getByTestId('day-tooltip')).toHaveTextContent('Failed1')
    await userEvent.unhover(bars[1])
    expect(screen.queryByTestId('day-tooltip')).toBeNull()
  })

  it('toggles to cost per day', async () => {
    render(<ActivityPanel series={d.series} onZoomDay={() => {}} />)
    expect(screen.getByTestId('activity-toggle-runs')).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByTestId('activity-toggle-cost'))
    expect(screen.getByTestId('activity-toggle-cost')).toHaveAttribute('aria-pressed', 'true')
    const bars = screen.getAllByTestId('day-bar')
    // niceMax(5) = 5 -> the $5 day is full height, the $3 day 60%
    expect((bars[1].firstElementChild as HTMLElement).style.height).toBe('100%')
    expect((bars[0].firstElementChild as HTMLElement).style.height).toBe('60%')
    expect(bars[0].querySelector('[data-outcome]')).toBeNull()
  })

  it('offers a way back from a custom window', async () => {
    const onReset = vi.fn()
    render(<ActivityPanel series={d.series} onZoomDay={() => {}} customWindow onResetWindow={onReset} />)
    await userEvent.click(screen.getByTestId('activity-back'))
    expect(onReset).toHaveBeenCalled()
  })

  it('has an empty state', () => {
    render(<ActivityPanel series={[]} onZoomDay={() => {}} />)
    expect(screen.getByTestId('activity-empty')).toBeInTheDocument()
    expect(dayDescription({ date: '2026-03-01', succeeded: 1, failed: 0, cancelled: 0, other: 0, cost_usd: 0 })).toContain('1 run (1 succeeded')
  })
})

describe('FailuresPanel', () => {
  beforeEach(() => getAttention.mockResolvedValue(makeAttention([makeItem({ id: 'a' }), makeItem({ id: 'b' })])))
  const props = { reasons: d.breakdowns.failure_reasons, activeReason: '', onReason: vi.fn() }

  it('ranks reasons with counts and shares, and filters on click', async () => {
    const onReason = vi.fn()
    renderApp(<FailuresPanel {...props} onReason={onReason} />)
    const rows = screen.getAllByTestId('reason-row')
    expect(rows[0]).toHaveTextContent('retries_exhausted')
    expect(rows[0]).toHaveTextContent('3 · 75%')
    expect(rows[1]).toHaveTextContent('1 · 25%')
    await userEvent.click(rows[0])
    expect(onReason).toHaveBeenCalledWith('retries_exhausted')
  })

  it('the active reason is pressed and a second click clears it', async () => {
    const onReason = vi.fn()
    renderApp(<FailuresPanel {...props} activeReason="step_error" onReason={onReason} />)
    const row = screen.getAllByTestId('reason-row').find((r) => r.getAttribute('data-reason') === 'step_error')!
    expect(row).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(row)
    expect(onReason).toHaveBeenCalledWith('')
  })

  it('has no "Needs you" list any more: one line links to the Inbox', async () => {
    renderApp(<FailuresPanel {...props} />, { path: '/dashboard', route: '/dashboard' })
    expect(screen.queryByTestId('attention-item')).toBeNull()
    await waitFor(() => expect(screen.getByTestId('dashboard-inbox-line')).toHaveTextContent('2 things need you.'))
    expect(screen.getByRole('link', { name: 'Open the Inbox' })).toHaveAttribute('href', '/inbox')
  })

  it('has empty states', () => {
    renderApp(<FailuresPanel {...props} reasons={[]} />)
    expect(screen.getByTestId('reasons-empty')).toBeInTheDocument()
  })
})

describe('SpendPanel', () => {
  const props = { byRole: d.breakdowns.by_role, byRepo: d.breakdowns.by_repo, byBoard: d.breakdowns.by_board, activeRepos: [], activeBoards: [], onRepo: vi.fn(), onBoard: vi.fn() }

  it('shows roles with absolute value and share, switching between cost and duration', async () => {
    render(<SpendPanel {...props} />)
    const roles = screen.getByTestId('spend-roles')
    expect(within(roles).getAllByTestId('spend-row')[0]).toHaveTextContent('coder')
    expect(roles).toHaveTextContent('$6.00 · 75%')
    await userEvent.click(screen.getByTestId('spend-toggle-duration'))
    expect(screen.getByTestId('spend-roles')).toHaveTextContent('1h00m · 86%')
  })

  it('clicking a repo or a board reports it', async () => {
    const onRepo = vi.fn()
    const onBoard = vi.fn()
    render(<SpendPanel {...props} onRepo={onRepo} onBoard={onBoard} />)
    await userEvent.click(within(screen.getByTestId('spend-places')).getByTestId('spend-row'))
    expect(onRepo).toHaveBeenCalledWith('widgets')
    await userEvent.click(screen.getByTestId('spend-where-boards'))
    await userEvent.click(within(screen.getByTestId('spend-places')).getByTestId('spend-row'))
    expect(onBoard).toHaveBeenCalledWith('widgets', 'default')
  })

  it('shows skill turns as their own entry and does not filter by it', async () => {
    const onBoard = vi.fn()
    const skills = { key: 'skills', label: 'skills', count: 3, cost_usd: 2, duration_ms: 0 }
    render(<SpendPanel {...props} onBoard={onBoard} byRole={[...props.byRole, skills]} byBoard={[...props.byBoard, { ...skills, label: 'Skills' }]} />)
    expect(within(screen.getByTestId('spend-roles')).getByText('skills')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('spend-where-boards'))
    const places = within(screen.getByTestId('spend-places'))
    expect(places.getAllByTestId('spend-row')).toHaveLength(2)
    await userEvent.click(places.getByRole('group', { name: /^Skills:/ }))  // a plain row, not a button
    expect(onBoard).not.toHaveBeenCalled()
  })

  it('splits board keys; explore has no workflow', () => {
    expect(splitBoardKey('a:default')).toEqual({ repo: 'a', workflow: 'default' })
    expect(splitBoardKey('a:explore')).toEqual({ repo: 'a', workflow: null })
  })

  it('has an empty state when nothing was spent', () => {
    render(<SpendPanel {...props} byRole={[]} byRepo={[]} byBoard={[]} />)
    expect(screen.getByTestId('spend-empty')).toBeInTheDocument()
  })
})
