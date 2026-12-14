import { render, screen, waitFor } from '@testing-library/react'
import { useRef } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useOverflowCount } from './use-overflow-count'

function Probe() {
  const box = useRef<HTMLDivElement>(null)
  const row = useRef<HTMLDivElement>(null)
  const n = useOverflowCount(box, row, 'k')
  return (
    <div ref={box}>
      <div ref={row}>
        <span data-measure="item">a</span>
        <span data-measure="item">b</span>
        <span data-measure="more">more</span>
      </div>
      <output data-testid="count">{String(n)}</output>
    </div>
  )
}

describe('useOverflowCount', () => {
  const original = Object.getOwnPropertyDescriptor(document, 'fonts')
  afterEach(() => {
    if (original) Object.defineProperty(document, 'fonts', original)
    else Reflect.deleteProperty(document, 'fonts')
    vi.restoreAllMocks()
  })

  it('measures again when the web fonts are ready', async () => {
    let ready: () => void = () => {}
    Object.defineProperty(document, 'fonts', { configurable: true, value: { ready: new Promise<void>((r) => { ready = r }) } })
    // the first measurement sees narrow links (all fit), after the font loads the links are wide
    let itemWidth = 10
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const w = this.dataset.measure === 'item' ? itemWidth : this.dataset.measure === 'more' ? 10 : 0
      return { width: w } as DOMRect
    })
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(50)
    render(<Probe />)
    expect(screen.getByTestId('count')).toHaveTextContent('2')
    itemWidth = 40
    ready()
    await waitFor(() => expect(screen.getByTestId('count')).toHaveTextContent('0'))
  })

  it('does not fail without document.fonts', () => {
    Object.defineProperty(document, 'fonts', { configurable: true, value: undefined })
    render(<Probe />)
    expect(screen.getByTestId('count')).toBeInTheDocument()
  })
})
