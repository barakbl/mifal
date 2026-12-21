import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { ChallengerPoint } from '@/lib/api/types'
import { ChallengerChart } from './ChallengerChart'

const pt = (day: number): ChallengerPoint => ({ start: `2026-12-${String(day).padStart(2, '0')}T00:00:00Z`, state: 'ok', clean_pass_rate: 0.5 }) as ChallengerPoint
const from = Date.UTC(2026, 11, 1)
const to = Date.UTC(2026, 11, 31)

describe('ChallengerChart', () => {
  it('shows the first, middle and last date on the time axis', () => {
    render(<ChallengerChart series={[pt(1), pt(8), pt(15), pt(22), pt(29)]} markers={[]} from={from} to={to} />)
    expect(screen.getAllByTestId('challenger-date').map((n) => n.textContent)).toEqual(['1 Dec', '15 Dec', '29 Dec'])
  })

  it('shows one date for one point and two for two', () => {
    const { rerender } = render(<ChallengerChart series={[pt(5)]} markers={[]} from={from} to={to} />)
    expect(screen.getAllByTestId('challenger-date')).toHaveLength(1)
    rerender(<ChallengerChart series={[pt(5), pt(9)]} markers={[]} from={from} to={to} />)
    expect(screen.getAllByTestId('challenger-date').map((n) => n.textContent)).toEqual(['5 Dec', '9 Dec'])
  })
})
