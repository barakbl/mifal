import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Select, SelectContent, SelectItem, SelectTrigger } from '@/components/ui/select'
import { readSafeInsets, safeCollisionPadding, useDismiss } from '@/components/ui/use-dismiss'

const orig = window.matchMedia
afterEach(() => { window.matchMedia = orig; vi.restoreAllMocks() })

function coarse(on: boolean) {
  window.matchMedia = ((q: string) => ({ matches: on && q === '(pointer: coarse)', media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} })) as unknown as typeof window.matchMedia
}

/** A root that keeps its own `open`, with a trigger the test can hide. */
function Probe({ onChange, trigger = true }: { onChange?: (o: boolean) => void; trigger?: boolean }) {
  const [open, setOpen] = useState(true)
  const props = useDismiss({ open, onOpenChange: (o: boolean) => { setOpen(o); onChange?.(o) } })
  return (
    <div>
      <span data-testid="state">{props.open ? 'open' : 'closed'}</span>
      {trigger && <button data-popup-open data-testid="trigger">More</button>}
    </div>
  )
}

const frame = () => act(async () => { await new Promise((r) => requestAnimationFrame(() => r(null))) })

describe('useDismiss', () => {
  it('stays open in jsdom: a trigger with no box on the first look is not "hidden"', async () => {
    coarse(true)
    render(<Probe />)
    await frame()
    expect(screen.getByTestId('state')).toHaveTextContent('open')
  })

  it('closes when the trigger, having had a box, loses it', async () => {
    coarse(false)
    const trigger = (rects: number) => vi.spyOn(HTMLElement.prototype, 'getClientRects').mockImplementation(() => ({ length: rects }) as unknown as DOMRectList)
    const spy = trigger(1)
    const onChange = vi.fn()
    render(<Probe onChange={onChange} />)
    await frame()
    expect(screen.getByTestId('state')).toHaveTextContent('open')
    spy.mockRestore()
    trigger(0)
    act(() => { window.dispatchEvent(new Event('resize')) })
    await frame()
    expect(screen.getByTestId('state')).toHaveTextContent('closed')
    expect(onChange).toHaveBeenCalledWith(false)
  })

  it('on a touch screen closes when the layout width changes, but a height-only change keeps it open', async () => {
    coarse(true)
    let width = 951
    vi.spyOn(document.documentElement, 'clientWidth', 'get').mockImplementation(() => width)
    render(<Probe />)
    await frame()
    const h = window.innerHeight
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: h - 300 }) // the keyboard
    act(() => { window.dispatchEvent(new Event('resize')) })
    await frame()
    expect(screen.getByTestId('state')).toHaveTextContent('open')
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: h })
    width = 466 // a fold
    act(() => { window.dispatchEvent(new Event('resize')) })
    await frame()
    expect(screen.getByTestId('state')).toHaveTextContent('closed')
  })

  it('a portrait screen whose keyboard makes it shorter than wide stays open', async () => {
    coarse(true)
    vi.spyOn(document.documentElement, 'clientWidth', 'get').mockImplementation(() => 669)
    const w = window.innerWidth, h = window.innerHeight
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 669 })
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 951 })
    render(<Probe />)
    await frame()
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 631 }) // a 320 px keyboard
    act(() => { window.dispatchEvent(new Event('resize')) })
    await frame()
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: w })
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: h })
    expect(screen.getByTestId('state')).toHaveTextContent('open')
  })

  it('with a mouse a width change alone keeps the popup open', async () => {
    coarse(false)
    let width = 1400
    vi.spyOn(document.documentElement, 'clientWidth', 'get').mockImplementation(() => width)
    render(<Probe />)
    await frame()
    width = 900
    act(() => { window.dispatchEvent(new Event('resize')) })
    await frame()
    expect(screen.getByTestId('state')).toHaveTextContent('open')
  })
})

describe('safe collision padding', () => {
  it('is 8 px plus the safe strips; jsdom has none', () => {
    expect(readSafeInsets()).toEqual({ top: 0, right: 0, bottom: 0, left: 0 })
    expect(safeCollisionPadding()).toEqual({ top: 8, right: 8, bottom: 8, left: 8 })
  })
})

describe('closed popups never measure the safe area (BoardPage perf)', () => {
  it('a closed tooltip, menu, popover and select never read the computed style', () => {
    const spy = vi.spyOn(window, 'getComputedStyle')
    render(
      <div>
        <Tooltip><TooltipTrigger>t</TooltipTrigger><TooltipContent>tip</TooltipContent></Tooltip>
        <DropdownMenu><DropdownMenuTrigger>m</DropdownMenuTrigger><DropdownMenuContent>x</DropdownMenuContent></DropdownMenu>
        <Popover><PopoverTrigger>p</PopoverTrigger><PopoverContent>x</PopoverContent></Popover>
        <Select><SelectTrigger>s</SelectTrigger><SelectContent><SelectItem value="a">a</SelectItem></SelectContent></Select>
      </div>,
    )
    expect(spy).not.toHaveBeenCalled()
  })
})
