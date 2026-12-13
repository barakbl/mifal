import { renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { keyboardInset, useVisualViewport } from './use-visual-viewport'

class FakeVV extends EventTarget {
  height = 800
  offsetTop = 0
}

describe('keyboardInset', () => {
  it('is what the visual viewport leaves of the layout viewport, never negative', () => {
    expect(keyboardInset(800, { height: 500, offsetTop: 0 })).toBe(300)
    expect(keyboardInset(800, { height: 500, offsetTop: 40 })).toBe(260)
    // iOS scrolled the visual viewport down 200px: the keyboard covers only the 100px below its bottom edge
    expect(keyboardInset(800, { height: 500, offsetTop: 200 })).toBe(100)
    expect(keyboardInset(800, { height: 800, offsetTop: 0 })).toBe(0)
    expect(keyboardInset(800, { height: 820, offsetTop: 0 })).toBe(0)
  })
})

describe('useVisualViewport', () => {
  const root = document.documentElement
  afterEach(() => { Reflect.deleteProperty(window, 'visualViewport') })

  it('publishes --vvh and --kb-inset, and data-keyboard while the keyboard is up', () => {
    const vv = new FakeVV()
    Object.defineProperty(window, 'visualViewport', { value: vv, configurable: true })
    Object.defineProperty(window, 'innerHeight', { value: 800, configurable: true })
    const { unmount } = renderHook(() => useVisualViewport())
    expect(root.style.getPropertyValue('--kb-inset')).toBe('0px')
    expect(root.hasAttribute('data-keyboard')).toBe(false)
    vv.height = 500
    vv.dispatchEvent(new Event('resize'))
    expect(root.style.getPropertyValue('--vvh')).toBe('500px')
    expect(root.style.getPropertyValue('--kb-inset')).toBe('300px')
    expect(root.getAttribute('data-keyboard')).toBe('open')
    unmount()
    expect(root.style.getPropertyValue('--kb-inset')).toBe('')
    expect(root.hasAttribute('data-keyboard')).toBe(false)
  })

  it('does nothing without visualViewport', () => {
    Object.defineProperty(window, 'visualViewport', { value: undefined, configurable: true })
    renderHook(() => useVisualViewport())
    expect(root.style.getPropertyValue('--vvh')).toBe('')
  })
})
