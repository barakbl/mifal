import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CloseTaskDialog } from './CloseTaskDialog'

describe('CloseTaskDialog', () => {
  it('closes with an empty reason', () => {
    const onConfirm = vi.fn()
    render(<CloseTaskDialog number={7} title="Broken" onClose={() => {}} onConfirm={onConfirm} />)
    fireEvent.click(screen.getByTestId('close-confirm'))
    expect(onConfirm).toHaveBeenCalledWith('')
  })

  it('sends the trimmed reason', () => {
    const onConfirm = vi.fn()
    render(<CloseTaskDialog number={7} title="Broken" onClose={() => {}} onConfirm={onConfirm} />)
    fireEvent.change(screen.getByLabelText('Reason (optional)'), { target: { value: '  not needed  ' } })
    fireEvent.click(screen.getByTestId('close-confirm'))
    expect(onConfirm).toHaveBeenCalledWith('not needed')
  })

  it('renders nothing when no task is picked', () => {
    render(<CloseTaskDialog number={null} onClose={() => {}} onConfirm={() => {}} />)
    expect(screen.queryByTestId('close-task-dialog')).toBeNull()
  })
})

describe('CloseTaskDialog copy', () => {
  it('warns that closing cannot be undone', () => {
    render(<CloseTaskDialog number={7} title="Broken" onClose={() => {}} onConfirm={() => {}} />)
    expect(screen.getByText(/can't be undone/)).toBeTruthy()
  })
})
