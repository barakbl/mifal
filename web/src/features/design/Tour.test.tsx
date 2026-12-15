import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Tour, TourButton } from './Tour'
import { TOUR, TOUR_KEY, markTourSeen, tourSeen } from './tourSteps'

beforeEach(() => {
  const store = new Map<string, string>()
  vi.stubGlobal('localStorage', { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) })
})

describe('Tour', () => {
  it('walks every step and ends with Done', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    render(<Tour open onClose={onClose} />)
    for (let i = 0; i < TOUR.length - 1; i++) {
      expect(screen.getByTestId('tour-count')).toHaveTextContent(`${i + 1} of ${TOUR.length}`)
      expect(screen.getByTestId('tour-title')).toHaveTextContent(TOUR[i].title)
      await user.click(screen.getByTestId('tour-next'))
    }
    await user.click(screen.getByTestId('tour-back'))
    await user.click(screen.getByTestId('tour-next'))
    await user.click(screen.getByTestId('tour-done'))
    expect(onClose).toHaveBeenCalledWith('done')
  })

  it('is skipped by the button and by Escape', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    render(<Tour open onClose={onClose} />)
    await user.click(screen.getByTestId('tour-skip'))
    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenNthCalledWith(1, 'skipped')
    expect(onClose).toHaveBeenNthCalledWith(2, 'skipped')
  })

  it('renders nothing when closed', () => {
    render(<Tour open={false} onClose={() => {}} />)
    expect(screen.queryByTestId('tour')).not.toBeInTheDocument()
  })
})

describe('the first-run highlight', () => {
  it('shows a dot until the tour was finished or skipped once', () => {
    expect(tourSeen()).toBe(false)
    const { rerender } = render(<TourButton highlighted={!tourSeen()} onClick={() => {}} />)
    expect(screen.getByTestId('tour-dot')).toBeInTheDocument()
    markTourSeen('skipped')
    expect(window.localStorage.getItem(TOUR_KEY)).toBe('skipped')
    rerender(<TourButton highlighted={!tourSeen()} onClick={() => {}} />)
    expect(screen.queryByTestId('tour-dot')).not.toBeInTheDocument()
  })
})
