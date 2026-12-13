import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { OverflowMenu } from './OverflowMenu'

describe('OverflowMenu', () => {
  it('is a 44 px trigger, phone only, that lists the actions and runs the chosen one', async () => {
    const close = vi.fn()
    const raise = vi.fn()
    render(
      <OverflowMenu items={[
        { id: 'close-design', label: 'Close design', destructive: true, onSelect: close },
        { id: 'raise-budget', label: 'Raise budget', onSelect: raise },
      ]} />,
    )
    const trigger = screen.getByTestId('more-actions')
    expect(trigger).toHaveAccessibleName('More actions')
    expect(trigger.className).toContain('size-11')
    expect(trigger.parentElement?.className).toContain('md:hidden')
    expect(screen.queryByTestId('close-design-menu')).not.toBeInTheDocument()
    await userEvent.click(trigger)
    const item = await screen.findByTestId('raise-budget-menu')
    expect(item.className).toContain('min-h-11')
    await userEvent.click(item)
    expect(raise).toHaveBeenCalledTimes(1)
    expect(close).not.toHaveBeenCalled()
  })

  it('takes a label, so the menus of one page can be told apart', () => {
    render(<OverflowMenu label="Design actions" testId="a" items={[{ id: 'x', label: 'X', onSelect: () => {} }]} />)
    expect(screen.getByTestId('a')).toHaveAccessibleName('Design actions')
  })

  it('renders nothing without actions', () => {
    const { container } = render(<OverflowMenu items={[]} />)
    expect(container).toBeEmptyDOMElement()
  })
})
