import { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { Segmented } from './Segmented'

function Harness() {
  const [v, setV] = useState<'a' | 'b' | 'c'>('a')
  return <Segmented label="Pick" value={v} onChange={setV} options={[{ value: 'a', label: 'A', hint: 'one' }, { value: 'b', label: 'B' }, { value: 'c', label: 'C' }]} />
}

describe('Segmented', () => {
  it('is a radiogroup with one checked radio and a roving tabindex', () => {
    render(<Harness />)
    expect(screen.getByRole('radiogroup', { name: 'Pick' })).toBeInTheDocument()
    const radios = screen.getAllByRole('radio')
    expect(radios.map((r) => r.getAttribute('aria-checked'))).toEqual(['true', 'false', 'false'])
    expect(radios.map((r) => r.tabIndex)).toEqual([0, -1, -1])
    expect(radios[0]).toHaveTextContent('A· one')
  })
  it('selects on click and moves with the arrow keys, wrapping', async () => {
    render(<Harness />)
    await userEvent.click(screen.getByRole('radio', { name: 'B' }))
    expect(screen.getByRole('radio', { name: 'B' })).toBeChecked()
    await userEvent.keyboard('{ArrowRight}{ArrowRight}')
    expect(screen.getByRole('radio', { name: /^A/ })).toBeChecked()
    expect(screen.getByRole('radio', { name: /^A/ })).toHaveFocus()
    await userEvent.keyboard('{ArrowLeft}')
    expect(screen.getByRole('radio', { name: 'C' })).toBeChecked()
  })
})
