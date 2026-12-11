import { afterEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { DisabledReason, Hint } from '@/components/hint'

const setPointer = (coarse: boolean) => {
  window.matchMedia = ((q: string) => ({
    matches: coarse && q === '(pointer: coarse)', media: q, addEventListener() {}, removeEventListener() {},
    addListener() {}, removeListener() {},
  })) as unknown as typeof window.matchMedia
}
const orig = window.matchMedia
afterEach(() => { window.matchMedia = orig })

describe('Hint', () => {
  it('opens a popover on tap on a touch screen', async () => {
    setPointer(true)
    render(<Hint text="Full board name"><span>Board…</span></Hint>)
    expect(screen.queryByTestId('hint-popover')).toBeNull()
    fireEvent.click(screen.getByText('Board…'))
    expect(await screen.findByTestId('hint-popover')).toHaveTextContent('Full board name')
  })

  it('describes the trigger for assistive technology', () => {
    setPointer(false)
    render(<Hint text="Why">chip</Hint>)
    const trigger = screen.getByText('chip')
    const id = trigger.getAttribute('aria-describedby')!
    expect(document.getElementById(id)).toHaveTextContent('Why')
    expect(trigger).toHaveAttribute('tabindex', '0')
  })

  it('leaves the tap to the parent link or button when not focusable', () => {
    setPointer(true)
    let clicked = false
    render(<button onClick={() => { clicked = true }}><Hint focusable={false} text="More">label</Hint></button>)
    fireEvent.click(screen.getByText('label'))
    expect(clicked).toBe(true)
    expect(screen.queryByTestId('hint-popover')).toBeNull()
    expect(document.querySelector('[role="button"][data-hint]')).toBeNull()
  })

  it('renders children untouched without text', () => {
    render(<Hint text="">plain</Hint>)
    expect(document.querySelector('[data-hint]')).toBeNull()
  })
})

describe('DisabledReason', () => {
  it('leaves the control alone without a reason', () => {
    render(<DisabledReason reason={null}><button>Go</button></DisabledReason>)
    expect(document.querySelector('[data-disabled-reason]')).toBeNull()
  })

  it('shows the reason on tap of a disabled button', async () => {
    setPointer(true)
    render(<DisabledReason reason="Paused"><button disabled>Go</button></DisabledReason>)
    fireEvent.click(document.querySelector('[data-hint]')!)
    expect(await screen.findByTestId('hint-popover')).toHaveTextContent('Paused')
  })

  it('prints the reason under the control when inline', () => {
    setPointer(false)
    render(<DisabledReason reason="Paused" inline><button disabled>Go</button></DisabledReason>)
    expect(screen.getAllByText('Paused').length).toBeGreaterThan(0)
  })
})
