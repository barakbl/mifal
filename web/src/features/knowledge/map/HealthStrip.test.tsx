import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { HealthKey } from '@/lib/api/types'
import { mapNote } from '../testData'
import { HealthStrip } from './HealthStrip'

const notes = [
  mapNote({ id: 'a', health: ['stale', 'new'] }),
  mapNote({ id: 'b', health: ['stale'] }),
  mapNote({ id: 'c', health: ['broken'] }),
  mapNote({ id: 'd', health: [] }),
]

function strip(filters: HealthKey[] = [], list = notes) {
  const onToggle = vi.fn()
  const onClear = vi.fn()
  render(<HealthStrip repo="acme/widgets" notes={list} filters={new Set(filters)} onToggle={onToggle} onClear={onClear} />)
  return { onToggle, onClear }
}

describe('HealthStrip', () => {
  it('shows a count per flag that has notes, and none for the rest', () => {
    strip()
    expect(screen.getByTestId('health-stale')).toHaveTextContent('2 stale')
    expect(screen.getByTestId('health-broken')).toHaveTextContent('1 broken')
    expect(screen.getByTestId('health-new')).toHaveTextContent('1 new')
    expect(screen.queryByTestId('health-pending')).not.toBeInTheDocument()
    expect(screen.queryByTestId('health-never')).not.toBeInTheDocument()
    expect(screen.queryByTestId('health-ok')).not.toBeInTheDocument()
  })

  it('applies a filter on click', async () => {
    const { onToggle } = strip()
    await userEvent.click(screen.getByTestId('health-stale'))
    expect(onToggle).toHaveBeenCalledWith('stale')
  })

  it('marks the active filter, which a click removes, and clears all of them', async () => {
    const { onToggle, onClear } = strip(['stale', 'broken'])
    expect(screen.getByTestId('health-stale')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('health-broken')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('any of these')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('health-stale'))
    expect(onToggle).toHaveBeenCalledWith('stale')
    await userEvent.click(screen.getByTestId('health-clear'))
    expect(onClear).toHaveBeenCalled()
  })

  it('keeps an active filter visible even when its count is 0', () => {
    strip(['pending'])
    expect(screen.getByTestId('health-pending')).toHaveAttribute('aria-pressed', 'true')
  })

  it('says all healthy and shows no counts when nothing needs attention', () => {
    strip([], [mapNote({ id: 'a' }), mapNote({ id: 'b' }), mapNote({ id: 'hub', is_hub: true, cluster: 'hub' })])
    expect(screen.getByTestId('health-ok')).toHaveTextContent('All 2 notes healthy')
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})
