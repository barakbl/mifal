import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { DisabledReason, Hint, LONG_PRESS_MS } from '@/components/hint'

const setPointer = (coarse: boolean) => {
  window.matchMedia = ((q: string) => ({
    matches: coarse && q === '(pointer: coarse)', media: q, addEventListener() {}, removeEventListener() {},
    addListener() {}, removeListener() {},
  })) as unknown as typeof window.matchMedia
}
const orig = window.matchMedia
afterEach(() => { window.matchMedia = orig; vi.useRealTimers() })

describe('Hint', () => {
  it('opens a popover on tap on a touch screen', async () => {
    setPointer(true)
    render(<Hint text="Full board name"><span>Board…</span></Hint>)
    expect(screen.queryByTestId('hint-popover')).toBeNull()
    fireEvent.click(screen.getByText('Board…'))
    expect(await screen.findByTestId('hint-popover')).toHaveTextContent('Full board name')
  })

  it('opens the tooltip when the link or button around a non-focusable hint takes keyboard focus', async () => {
    setPointer(false)
    render(<button>go <Hint focusable={false} text="Why this">chip</Hint></button>)
    expect(screen.queryByText('Why this', { selector: '[data-slot="tooltip-content"]' })).toBeNull()
    act(() => { screen.getByRole('button').focus() })
    expect(await screen.findByText('Why this', { selector: '[data-slot="tooltip-content"]' })).toBeTruthy()
    fireEvent.keyDown(screen.getByRole('button'), { key: 'Escape' })
    await vi.waitFor(() => expect(screen.queryByText('Why this', { selector: '[data-slot="tooltip-content"]' })).toBeNull())
    act(() => { screen.getByRole('button').blur() })
    act(() => { screen.getByRole('button').focus() })
    expect(await screen.findByText('Why this', { selector: '[data-slot="tooltip-content"]' })).toBeTruthy()
    act(() => { screen.getByRole('button').blur() })
    await vi.waitFor(() => expect(screen.queryByText('Why this', { selector: '[data-slot="tooltip-content"]' })).toBeNull())
  })

  it('describes the trigger for assistive technology', () => {
    setPointer(false)
    render(<Hint text="Why">chip</Hint>)
    const trigger = screen.getByText('chip')
    const id = trigger.getAttribute('aria-describedby')!
    expect(document.getElementById(id)).toHaveTextContent('Why')
    expect(trigger).toHaveAttribute('tabindex', '0')
  })

  it('leaves a short tap to the parent link or button when not focusable', () => {
    setPointer(true)
    vi.useFakeTimers()
    let clicked = false
    render(<button onClick={() => { clicked = true }}><Hint focusable={false} text="More">label</Hint></button>)
    const label = screen.getByText('label')
    fireEvent.pointerDown(label, { pointerType: 'touch', clientX: 5, clientY: 5 })
    act(() => { vi.advanceTimersByTime(LONG_PRESS_MS - 100) })
    fireEvent.pointerUp(label, { pointerType: 'touch' })
    act(() => { vi.advanceTimersByTime(LONG_PRESS_MS * 2) })
    fireEvent.click(label)
    expect(clicked).toBe(true)
    expect(screen.queryByTestId('hint-popover')).toBeNull()
  })

  it('shows the hint on a long press and swallows the click that follows', () => {
    setPointer(true)
    vi.useFakeTimers()
    let clicked = false
    render(<button onClick={() => { clicked = true }}><Hint focusable={false} text="More">label</Hint></button>)
    const label = screen.getByText('label')
    fireEvent.pointerDown(label, { pointerType: 'touch', clientX: 5, clientY: 5 })
    act(() => { vi.advanceTimersByTime(LONG_PRESS_MS + 10) })
    fireEvent.pointerUp(label, { pointerType: 'touch' })
    fireEvent.click(label)
    expect(clicked).toBe(false)
    expect(screen.getByTestId('hint-popover')).toHaveTextContent('More')
    // the next tap is not swallowed
    fireEvent.pointerDown(label, { pointerType: 'touch', clientX: 5, clientY: 5 })
    fireEvent.pointerUp(label, { pointerType: 'touch' })
    fireEvent.click(label)
    expect(clicked).toBe(true)
  })

  it('cancels the long press when the finger moves (a scroll)', () => {
    setPointer(true)
    vi.useFakeTimers()
    render(<button><Hint focusable={false} text="More">label</Hint></button>)
    const label = screen.getByText('label')
    fireEvent.pointerDown(label, { pointerType: 'touch', clientX: 5, clientY: 5 })
    fireEvent.pointerMove(label, { pointerType: 'touch', clientX: 5, clientY: 60 })
    act(() => { vi.advanceTimersByTime(LONG_PRESS_MS + 10) })
    expect(screen.queryByTestId('hint-popover')).toBeNull()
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
