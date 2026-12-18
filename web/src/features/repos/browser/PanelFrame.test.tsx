import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Button } from '@/components/ui/button'
import { Kickoff } from '../create/Kickoff'
import { PanelMode, StepFrame } from './PanelFrame'

describe('StepFrame', () => {
  it('in the panel: back chevron, eyebrow, title and the footer actions', async () => {
    const user = userEvent.setup()
    const onBack = vi.fn()
    render(
      <PanelMode.Provider value>
        <StepFrame testId="x" eyebrow="~/dev/new-idea" title="New GitHub repo" onBack={onBack} footer={<Button>Go</Button>}>body</StepFrame>
      </PanelMode.Provider>,
    )
    expect(screen.getByTestId('panel-eyebrow')).toHaveTextContent('~/dev/new-idea')
    expect(screen.getByRole('heading', { name: 'New GitHub repo' })).toBeInTheDocument()
    expect(screen.getByRole('contentinfo')).toContainElement(screen.getByRole('button', { name: 'Go' }))
    await user.click(screen.getByTestId('panel-back'))
    expect(onBack).toHaveBeenCalledOnce()
  })

  it('no back chevron without onBack', () => {
    render(<PanelMode.Provider value><StepFrame testId="x" eyebrow="e" title="t">b</StepFrame></PanelMode.Provider>)
    expect(screen.queryByTestId('panel-back')).toBeNull()
  })

  it('on the phone: a plain heading, no panel', () => {
    render(<StepFrame testId="x" eyebrow="e" title="Title" onBack={vi.fn()} footer={<Button>Go</Button>}>b</StepFrame>)
    expect(screen.queryByTestId('step-panel')).toBeNull()
    expect(screen.queryByTestId('panel-back')).toBeNull()
    expect(screen.getByRole('heading', { name: 'Title' })).toBeInTheDocument()
  })

  it('the footer submit button submits the form that wraps the panel', async () => {
    const user = userEvent.setup()
    const onPlan = vi.fn()
    render(<PanelMode.Provider value><Kickoff name="n" onLater={vi.fn()} onPlan={onPlan} /></PanelMode.Provider>)
    await user.type(screen.getByTestId('kickoff-text'), 'A thing')
    await user.click(screen.getByTestId('kickoff-plan'))
    expect(onPlan).toHaveBeenCalledWith('A thing')
    expect(screen.getByTestId('step-panel')).toBeInTheDocument()
  })
})
