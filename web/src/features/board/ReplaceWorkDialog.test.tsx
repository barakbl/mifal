import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { ReplaceWorkDialog } from './ReplaceWorkDialog'

function setup(open = true) {
  const onCancel = vi.fn()
  const onConfirm = vi.fn()
  render(<ReplaceWorkDialog open={open} title="Retry #7 from scratch?" prNumber={70} onCancel={onCancel} onConfirm={onConfirm} />)
  return { onCancel, onConfirm }
}

describe('ReplaceWorkDialog', () => {
  it('names the PR whose work is replaced and does nothing until asked', () => {
    const { onConfirm } = setup()
    expect(screen.getByTestId('retry-dialog')).toHaveTextContent('This replaces the work on PR #70')
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('"Replace the work" confirms', async () => {
    const { onConfirm } = setup()
    await userEvent.click(screen.getByTestId('retry-confirm'))
    expect(onConfirm).toHaveBeenCalledTimes(1)
  })

  it('"Keep the work" closes without confirming', async () => {
    const { onConfirm, onCancel } = setup()
    await userEvent.click(screen.getByRole('button', { name: 'Keep the work' }))
    expect(onConfirm).not.toHaveBeenCalled()
    expect(onCancel).toHaveBeenCalled()
  })

  it('renders nothing while closed', () => {
    setup(false)
    expect(screen.queryByTestId('retry-dialog')).not.toBeInTheDocument()
  })
})
