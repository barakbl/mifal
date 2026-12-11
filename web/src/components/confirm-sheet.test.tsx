import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { ConfirmSheet, TypedYesConfirm } from './confirm-sheet'

const typed = (over: Partial<React.ComponentProps<typeof TypedYesConfirm>> = {}) => {
  const onConfirm = vi.fn()
  const onCancel = vi.fn()
  render(<TypedYesConfirm open title="Sure?" confirmLabel="Go" pendingLabel="Going…" inputTestId="in" confirmTestId="go" onConfirm={onConfirm} onCancel={onCancel} {...over} />)
  return { onConfirm, onCancel }
}

describe('ConfirmSheet', () => {
  it('is an alertdialog with the confirm button focused', async () => {
    render(<ConfirmSheet open title="Start now?" description="Can’t be undone." confirmLabel="Start" confirmTestId="ok" onConfirm={vi.fn()} onCancel={vi.fn()} />)
    expect(await screen.findByRole('alertdialog')).toHaveTextContent('Can’t be undone.')
    await waitFor(() => expect(screen.getByTestId('ok')).toHaveFocus())
  })
})

describe('TypedYesConfirm', () => {
  it('focuses the input when it opens and confirms only after "yes"', async () => {
    const { onConfirm } = typed()
    expect(await screen.findByRole('alertdialog')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('in')).toHaveFocus())
    expect(screen.getByTestId('go')).toBeDisabled()
    await userEvent.keyboard('ye{Enter}')
    expect(onConfirm).not.toHaveBeenCalled()
    await userEvent.keyboard('S{Enter}')
    expect(onConfirm).toHaveBeenCalledWith('yeS')
  })

  it('shows the pending state and disables the box', async () => {
    typed({ pending: true })
    expect(await screen.findByTestId('go')).toHaveTextContent('Going…')
    expect(screen.getByTestId('go')).toBeDisabled()
    expect(screen.getByTestId('in')).toBeDisabled()
  })
})
