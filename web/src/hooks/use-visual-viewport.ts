import { useEffect } from 'react'

/** A keyboard is "open" when the visual viewport is at least this much shorter than the layout viewport. */
export const KEYBOARD_MIN_INSET = 120

type VV = Pick<VisualViewport, 'height' | 'offsetTop'>

/**
 * How much of the bottom of the layout viewport the on-screen keyboard (or any browser UI) covers, in px.
 * `offsetTop` is subtracted: iOS scrolls the visual viewport down inside the layout viewport, and a fixed element is laid
 * out against the layout viewport, so only the part below the visual viewport's bottom edge is covered.
 */
export function keyboardInset(innerHeight: number, vv: VV): number {
  return Math.max(0, Math.round(innerHeight - vv.height - vv.offsetTop))
}

const isField = (el: Element | null): el is HTMLElement =>
  !!el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || (el as HTMLElement).isContentEditable)

/**
 * Publishes the visual viewport as CSS variables on <html> (`--vvh`, `--kb-inset`) and `data-keyboard="open"` while an
 * on-screen keyboard is up. iOS Safari does not shrink `dvh` for the keyboard, so sheets and composers size from these.
 * Without `visualViewport` (old browsers, jsdom) nothing is set and the CSS falls back to `100dvh` / `0px`.
 * Mount once, at the app root. Also scrolls a focused field into view once the keyboard has resized the viewport.
 */
export function useVisualViewport(): void {
  useEffect(() => {
    const vv = window.visualViewport
    if (!vv) return
    const root = document.documentElement
    let pendingScroll = false
    const apply = () => {
      const inset = keyboardInset(window.innerHeight, vv)
      root.style.setProperty('--vvh', `${Math.round(vv.height)}px`)
      root.style.setProperty('--kb-inset', `${inset}px`)
      if (inset > KEYBOARD_MIN_INSET) root.setAttribute('data-keyboard', 'open')
      else root.removeAttribute('data-keyboard')
      if (pendingScroll) {
        pendingScroll = false
        const el = document.activeElement
        if (isField(el)) el.scrollIntoView?.({ block: 'nearest' })
      }
    }
    const onFocusIn = (e: FocusEvent) => {
      const t = e.target as Element | null
      if (!isField(t)) return
      // the keyboard opens after focus: scroll when the viewport has resized; if it never does (hardware keyboard), next frame
      pendingScroll = true
      requestAnimationFrame(() => {
        if (!pendingScroll) return
        pendingScroll = false
        t.scrollIntoView?.({ block: 'nearest' })
      })
    }
    apply()
    vv.addEventListener('resize', apply)
    vv.addEventListener('scroll', apply)
    document.addEventListener('focusin', onFocusIn)
    return () => {
      vv.removeEventListener('resize', apply)
      vv.removeEventListener('scroll', apply)
      document.removeEventListener('focusin', onFocusIn)
      for (const p of ['--vvh', '--kb-inset']) root.style.removeProperty(p)
      root.removeAttribute('data-keyboard')
    }
  }, [])
}
