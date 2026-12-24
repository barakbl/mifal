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
  it('renders a plain wrapper with a fine pointer, and the same wrapper without role=button, so the 44 px rule skips it', () => {
    setPointer(false)
    const { container } = render(<Hint text="Full board name"><span>Board…</span></Hint>)
    const wrapper = container.querySelector('[data-hint]')!
    expect(wrapper.getAttribute('role')).toBeNull()
    expect(wrapper.className).toContain('inline-flex')
  })

  it('marks the wrapper on touch with data-hint, whose touch area is an invisible pseudo-element (index.css), never a taller box', () => {
    setPointer(true)
    const { container } = render(<Hint text="Full board name"><span>Board…</span></Hint>)
    const wrapper = container.querySelector('[data-hint]')!
    expect(wrapper).toBeTruthy()
    expect(wrapper.getAttribute('style') ?? '').not.toMatch(/min-height|height/)
  })

  it('opens a popover on tap on a touch screen', async () => {
    setPointer(true)
    render(<Hint text="Full board name"><span>Board…</span></Hint>)
    expect(screen.queryByTestId('hint-popover')).toBeNull()
    fireEvent.click(screen.getByText('Board…'))
    expect(await screen.findByTestId('hint-popover')).toHaveTextContent('Full board name')
  })

  const tip = (t: string) => screen.queryByText(t, { selector: '[data-slot="tooltip-content"]' })

  it('opens no tooltip when the button around a non-focusable hint takes keyboard focus', () => {
    setPointer(false)
    render(<button>go <Hint focusable={false} text="Why this">chip</Hint></button>)
    act(() => { screen.getByRole('button').focus() })
    expect(tip('Why this')).toBeNull()
  })

  it('opens no hint when a tabindex=-1 scroller around hints takes focus', () => {
    setPointer(false)
    render(<div tabIndex={-1} data-testid="scroller"><Hint focusable={false} text="One"><a href="#a">a</a></Hint><Hint focusable={false} text="Two"><a href="#b">b</a></Hint></div>)
    act(() => { screen.getByTestId('scroller').focus() })
    expect(tip('One')).toBeNull()
    expect(tip('Two')).toBeNull()
  })

  it('opens the hint when the link inside takes keyboard focus; Escape and blur close it', async () => {
    setPointer(false)
    render(<Hint focusable={false} text="Why this"><a href="#a">link</a></Hint>)
    act(() => { screen.getByRole('link').focus() })
    expect(await screen.findByText('Why this', { selector: '[data-slot="tooltip-content"]' })).toBeTruthy()
    fireEvent.keyDown(screen.getByRole('link'), { key: 'Escape' })
    await vi.waitFor(() => expect(tip('Why this')).toBeNull())
    act(() => { screen.getByRole('link').blur() })
    act(() => { screen.getByRole('link').focus() })
    expect(await screen.findByText('Why this', { selector: '[data-slot="tooltip-content"]' })).toBeTruthy()
    act(() => { screen.getByRole('link').blur() })
    await vi.waitFor(() => expect(tip('Why this')).toBeNull())
  })

  it('does not open on pointer focus', () => {
    setPointer(false)
    render(<Hint focusable={false} text="Why this"><a href="#a">link</a></Hint>)
    const link = screen.getByRole('link')
    fireEvent.pointerDown(link)
    act(() => { link.focus() })
    expect(tip('Why this')).toBeNull()
  })

  it('opens none when Tab lands on a card button with hints inside', () => {
    setPointer(false)
    render(<button>card <Hint focusable={false} text="Avatar tip"><span>A</span></Hint><Hint focusable={false} text="Time tip"><span>1s</span></Hint></button>)
    act(() => { screen.getByRole('button').focus() })
    expect(tip('Avatar tip')).toBeNull()
    expect(tip('Time tip')).toBeNull()
  })

  it('opening a second hint closes the first', async () => {
    setPointer(false)
    render(<><Hint focusable={false} text="First"><a href="#a">a</a></Hint><Hint focusable={false} text="Second"><a href="#b">b</a></Hint></>)
    act(() => { screen.getByText('a').focus() })
    expect(await screen.findByText('First', { selector: '[data-slot="tooltip-content"]' })).toBeTruthy()
    act(() => { screen.getByText('b').focus() })
    expect(await screen.findByText('Second', { selector: '[data-slot="tooltip-content"]' })).toBeTruthy()
    await vi.waitFor(() => expect(tip('First')).toBeNull())
  })

  it('closes an open hint when something scrolls', async () => {
    setPointer(false)
    render(<div data-testid="scroller"><Hint focusable={false} text="Why this"><a href="#a">link</a></Hint></div>)
    act(() => { screen.getByRole('link').focus() })
    expect(await screen.findByText('Why this', { selector: '[data-slot="tooltip-content"]' })).toBeTruthy()
    fireEvent.scroll(screen.getByTestId('scroller'))
    await vi.waitFor(() => expect(tip('Why this')).toBeNull())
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
