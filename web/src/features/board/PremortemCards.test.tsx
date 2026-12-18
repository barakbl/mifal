import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { PremortemRisk } from '@/lib/api/types'
import { PremortemCards } from './PremortemCards'

const RISKS: PremortemRisk[] = [
  { risk: 'The Planner stops to ask about the scope', why_here: 'server/src/mifal/draft_chat.py has two entry points', likelihood: 'high', sign: 'planner_question', prevention: 'State the scope in the ticket' },
  { risk: 'A check fails on a test that reads the clock', why_here: 'tests/test_x.py:12', likelihood: 'medium', sign: 'check_failed:tests', prevention: 'Use the fake clock' },
  { risk: 'A reviewer blocks on missing error handling', why_here: 'an earlier run of #900', likelihood: 'low', sign: 'review_blocking', prevention: 'Handle the error path' },
]

const width = window.innerWidth
afterEach(() => {
  window.innerWidth = width
})

describe.each([['phone', 375], ['desktop', 1280]])('PremortemCards on a %s', (_name, w) => {
  it('shows each risk with its likelihood, sign, evidence and prevention, and cannot overflow sideways', () => {
    window.innerWidth = w
    render(<PremortemCards risks={RISKS} applied={false} onApply={vi.fn()} />)
    const cards = screen.getAllByTestId('premortem-risk')
    expect(cards).toHaveLength(3)
    expect(within(cards[0]).getByTestId('premortem-likelihood')).toHaveTextContent('high')
    expect(within(cards[1]).getByTestId('premortem-sign')).toHaveTextContent('check_failed:tests')
    expect(cards[2]).toHaveTextContent('an earlier run of #900')
    expect(cards[2]).toHaveTextContent('Prevention: Handle the error path')
    // one column on a phone, two from md; text wraps and the cards may shrink
    expect(screen.getByRole('list').className).toContain('grid-cols-1')
    expect(screen.getByRole('list').className).toContain('md:grid-cols-2')
    for (const card of cards) {
      expect(card.className).toContain('min-w-0')
      expect(card.querySelector('p.break-words')).not.toBeNull()
    }
    expect(screen.getByRole('list').innerHTML).not.toMatch(/\bw-\[\d|min-w-\[\d|whitespace-nowrap/)
    expect(screen.getByTestId('premortem-apply').className).toContain('max-sm:h-10') // a touch-sized button on a phone
  })
})

describe('PremortemCards actions', () => {
  it('"Add to ticket" calls onApply once and shows Added to ticket after', async () => {
    const onApply = vi.fn()
    const { rerender } = render(<PremortemCards risks={RISKS} applied={false} onApply={onApply} />)
    await userEvent.click(screen.getByTestId('premortem-apply'))
    expect(onApply).toHaveBeenCalledTimes(1)
    rerender(<PremortemCards risks={RISKS} applied onApply={onApply} />)
    expect(screen.getByTestId('premortem-apply')).toBeDisabled()
    expect(screen.getByTestId('premortem-apply')).toHaveTextContent('Added to ticket')
  })
})
