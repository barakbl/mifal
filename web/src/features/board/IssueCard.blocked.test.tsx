import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { BlockedBy } from './IssueCard'

const b = (number: number, title: string) => ({ repo: 'o/r', number, title, url: `https://x/${number}` })

describe('BlockedBy', () => {
  it('shows the number and a truncated title inline, with the full title in the accessible name', () => {
    render(<BlockedBy card={{ number: 5, blocked_by: [b(827, 'A very long title that does not fit')] } as never} repo="o/r" />)
    const link = screen.getByTestId('blocker-5-o/r-827')
    expect(link).toHaveTextContent('#827')
    expect(link).toHaveTextContent('A very long title that does not fit')
    expect(screen.getByTestId('blocker-title')).toHaveClass('truncate')
    expect(link).toHaveAccessibleName(/Blocked by .*827.*A very long title that does not fit/)
  })

  it('gives each of several blockers its own link and title', () => {
    render(<BlockedBy card={{ number: 5, blocked_by: [b(1, 'One'), b(2, 'Two')] } as never} repo="o/r" />)
    expect(screen.getAllByTestId('blocker-title').map((e) => e.textContent)).toEqual([' · One', ' · Two'])
    expect(screen.getAllByRole('link')).toHaveLength(2)
  })
})
