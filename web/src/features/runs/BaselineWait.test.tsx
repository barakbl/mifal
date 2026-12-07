import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { BaselineWait } from './BaselineWait'
import type { WaitingOn } from '@/lib/api/types'

const T0 = Date.parse('2026-12-07T17:00:00Z')
const base: WaitingOn = { kind: 'baseline', sha: '48263c5abcdef', since: '2026-12-07T17:00:00Z' }

describe('BaselineWait', () => {
  it('shows the counts of the baseline run, its sha and the time', () => {
    render(<BaselineWait waiting={{ ...base, done: 412, total: 1180, failed: 3 }} now={T0 + 38 * 60_000} />)
    expect(screen.getByText('Checking the failures on main')).toBeInTheDocument()
    expect(screen.getByText('48263c5')).toBeInTheDocument()
    expect(screen.getByTestId('baseline-wait-counts')).toHaveTextContent('412 of 1,180 tests')
    expect(screen.getByTestId('baseline-wait-time')).toHaveTextContent('38m')
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '412')
  })

  it('says it waits for a test slot, with how many are ahead', () => {
    render(<BaselineWait waiting={{ ...base, ahead: 2 }} now={T0 + 60_000} />)
    expect(screen.getByTestId('baseline-wait-slot')).toHaveTextContent('waiting for a test slot · 2 ahead')
    expect(screen.getByRole('progressbar')).not.toHaveAttribute('aria-valuenow')
  })

  it('wraps on a narrow screen: the text row may wrap and has no fixed width', () => {
    render(<BaselineWait waiting={{ ...base, done: 1, total: 2 }} now={T0} />)
    const row = screen.getByText('Checking the failures on main').parentElement!
    expect(row.className).toContain('flex-wrap')
    expect(row.className).not.toMatch(/(^|\s)w-\d|min-w-\[/)
  })
})
