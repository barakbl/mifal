import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { NavBadge } from './app-nav'

describe('NavBadge', () => {
  it('renders nothing for zero, the count otherwise, capped at 99+', () => {
    const { rerender, container } = render(<NavBadge count={0} />)
    expect(container).toBeEmptyDOMElement()
    rerender(<NavBadge count={4} />)
    expect(screen.getByTestId('nav-badge')).toHaveTextContent('4')
    expect(screen.getByLabelText('4 pending')).toBeInTheDocument()
    rerender(<NavBadge count={120} />)
    expect(screen.getByTestId('nav-badge')).toHaveTextContent('99+')
  })
})
