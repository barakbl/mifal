import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { useComposerKeys } from '@/lib/composer-keys'

function Box({ send }: { send: () => void }) {
  const { onKeyDown } = useComposerKeys(send)
  return <textarea aria-label="m" onKeyDown={onKeyDown} />
}
const setPointer = (coarse: boolean) => {
  window.matchMedia = ((q: string) => ({
    matches: coarse && q === '(pointer: coarse)', media: q, addEventListener() {}, removeEventListener() {},
    addListener() {}, removeListener() {},
  })) as unknown as typeof window.matchMedia
}
const orig = window.matchMedia
afterEach(() => { window.matchMedia = orig })

describe('useComposerKeys', () => {
  it('fine pointer: Enter sends, Shift+Enter does not', () => {
    setPointer(false)
    const send = vi.fn()
    render(<Box send={send} />)
    const el = screen.getByLabelText('m')
    expect(fireEvent.keyDown(el, { key: 'Enter' })).toBe(false)
    expect(send).toHaveBeenCalledTimes(1)
    expect(fireEvent.keyDown(el, { key: 'Enter', shiftKey: true })).toBe(true)
    expect(send).toHaveBeenCalledTimes(1)
  })
  it('ignores IME composition', () => {
    setPointer(false)
    const send = vi.fn()
    render(<Box send={send} />)
    fireEvent.keyDown(screen.getByLabelText('m'), { key: 'Enter', isComposing: true })
    expect(send).not.toHaveBeenCalled()
  })
  it('touch: Return is a new line', () => {
    setPointer(true)
    const send = vi.fn()
    render(<Box send={send} />)
    expect(fireEvent.keyDown(screen.getByLabelText('m'), { key: 'Enter' })).toBe(true)
    expect(send).not.toHaveBeenCalled()
  })
  it('Cmd/Ctrl+Enter sends on both', () => {
    for (const coarse of [true, false]) {
      setPointer(coarse)
      const send = vi.fn()
      const { unmount } = render(<Box send={send} />)
      fireEvent.keyDown(screen.getByLabelText('m'), { key: 'Enter', metaKey: true })
      expect(send).toHaveBeenCalledTimes(1)
      unmount()
    }
  })
})
