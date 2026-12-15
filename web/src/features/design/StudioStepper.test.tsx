import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { StudioStepper } from './StudioStepper'
import { deriveSteps, nextAction, type StudioInput } from './studioSteps'

const base: StudioInput = {
  briefApproved: true, openQuestions: 1, planned: true, built: 0, hasOption: false, busy: false, screensDone: 0, screensTotal: 0, noShot: 0, openChanges: 0,
}
function show(shown: 'brief' | 'build' = 'build', i: StudioInput = base) {
  const steps = deriveSteps(i)
  const onSelect = vi.fn()
  render(<StudioStepper steps={steps} shown={shown} next={nextAction(steps, i)} onSelect={onSelect} />)
  return onSelect
}

describe('StudioStepper', () => {
  it('marks done, current and not started, with the missing count', () => {
    show()
    expect(screen.getByTestId('step-brief')).toHaveAttribute('data-state', 'done')
    expect(screen.getByTestId('step-missing-brief')).toHaveTextContent('1')
    expect(screen.getByTestId('step-build')).toHaveAttribute('data-state', 'current')
    expect(screen.getByTestId('step-build')).toHaveAttribute('aria-current', 'step')
    expect(screen.getByTestId('step-refine')).toHaveAttribute('data-state', 'not-started')
  })
  it('jumps back to a done step', () => {
    const onSelect = show()
    fireEvent.click(screen.getByTestId('step-brief'))
    expect(onSelect).toHaveBeenCalledWith('brief')
  })
  it('a step not started says why and does not open', () => {
    const onSelect = show()
    fireEvent.click(screen.getByTestId('step-refine'))
    expect(onSelect).not.toHaveBeenCalled()
    expect(screen.getByTestId('step-why')).toHaveTextContent('Build an option first.')
  })
  it('shows the one next action, with a jump when you are on another step', () => {
    const onSelect = show('brief')
    expect(screen.getByTestId('next-title')).toHaveTextContent('Build the options')
    fireEvent.click(screen.getByTestId('next-go'))
    expect(onSelect).toHaveBeenCalledWith('build')
  })
})

describe('StudioStepper finish gate', () => {
  it('shows why Finish is not offered when no onFinish is given', () => {
    const input = { briefApproved: true, openQuestions: 0, planned: true, built: 1, hasOption: true, busy: false, screensDone: 1, screensTotal: 1, noShot: 0, openChanges: 0 }
    const steps = deriveSteps(input)
    render(<StudioStepper steps={steps} shown="finish" next={nextAction(steps, input)} onSelect={() => {}} />)
    expect(screen.queryByTestId('next-go')).toBeNull()
    expect(screen.getByTestId('next-blocked')).toBeTruthy()
  })
})
