import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { CostChip } from './ChallengeChips'

describe('CostChip (D9)', () => {
  it('shows a measured cost filled, without est.', () => {
    render(<CostChip amount={38.4} unit="$ a week" />)
    const chip = screen.getByTestId('chip-cost')
    expect(chip.textContent).toBe('$38.40/wk')
    expect(chip.dataset.basis).toBe('measured')
  })

  it('shows an estimated cost dashed with est.', () => {
    render(<CostChip amount={46.2} unit="$ a week est." />)
    const chip = screen.getByTestId('chip-cost')
    expect(chip.textContent).toBe('≈$46.20/wk est.')
    expect(chip.dataset.basis).toBe('estimated')
    expect(chip.className).toContain('border-dashed')
  })

  it('says the cost is not known yet when there is no number', () => {
    render(<CostChip amount={null} unit="" />)
    expect(screen.getByTestId('chip-cost').textContent).toBe('cost not known yet')
    expect(screen.getByTestId('chip-cost').dataset.basis).toBe('unknown')
  })

  it('follows another unit after the number, and a round for money', () => {
    const { unmount } = render(<CostChip amount={3} unit="min a run" />)
    expect(screen.getByTestId('chip-cost').textContent).toBe('≈3 min a run est.')
    unmount()
    render(<CostChip amount={1.12} unit="$ a round" />)
    expect(screen.getByTestId('chip-cost').textContent).toMatch(/^\$1\.12/)
    expect(screen.getByTestId('chip-cost').dataset.basis).toBe('measured')
  })
})
