import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Kickoff } from './Kickoff'

describe('Kickoff', () => {
  it('asks what is being built; Plan it waits for text (R36)', async () => {
    const user = userEvent.setup()
    const onPlan = vi.fn()
    render(<Kickoff name="new-idea" onLater={vi.fn()} onPlan={onPlan} />)
    expect(screen.getByRole('heading', { name: 'What are you building?' })).toBeInTheDocument()
    expect(screen.getByText('new-idea is ready')).toBeInTheDocument()
    expect(screen.getByTestId('kickoff-plan')).toBeDisabled()
    await user.type(screen.getByTestId('kickoff-text'), '   ')
    expect(screen.getByTestId('kickoff-plan')).toBeDisabled()
    await user.type(screen.getByTestId('kickoff-text'), 'A pantry list')
    await user.click(screen.getByTestId('kickoff-plan'))
    expect(onPlan).toHaveBeenCalledWith('A pantry list')
  })

  it('Later leaves without planning', async () => {
    const user = userEvent.setup()
    const onLater = vi.fn()
    const onPlan = vi.fn()
    render(<Kickoff name="x" onLater={onLater} onPlan={onPlan} />)
    await user.click(screen.getByTestId('kickoff-later'))
    expect(onLater).toHaveBeenCalledTimes(1)
    expect(onPlan).not.toHaveBeenCalled()
  })
})
