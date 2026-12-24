import { useCallback, useEffect, useRef, useState } from 'react'

/** What a popup's `onOpenChange` gets when it is closed by a fold, a turn or a hidden trigger (the shape base-ui passes). */
export interface DismissDetails {
  reason: 'fold'
  event: Event
  cancel: () => void
  allowPropagation: () => void
  isCanceled: boolean
  isPropagationAllowed: boolean
}

interface OpenProps {
  open?: boolean
  defaultOpen?: boolean
  // base-ui hands over (open, details); the details differ per primitive, so they stay untyped here
  onOpenChange?: (open: boolean, details: never) => void
}

/** The safe-area strips in px (`--safe-*`, see index.css), for a popup's collision padding. Read through a probe: the variables hold env(). */
export function readSafeInsets(): { top: number; right: number; bottom: number; left: number } {
  const zero = { top: 0, right: 0, bottom: 0, left: 0 }
  if (typeof document === 'undefined' || !document.body) return zero
  const probe = document.createElement('div')
  probe.style.cssText = 'position:fixed;visibility:hidden;pointer-events:none;padding:var(--safe-top,0px) var(--safe-right,0px) var(--safe-bottom,0px) var(--safe-left,0px)'
  document.body.appendChild(probe)
  const cs = getComputedStyle(probe)
  const out = { top: parseFloat(cs.paddingTop) || 0, right: parseFloat(cs.paddingRight) || 0, bottom: parseFloat(cs.paddingBottom) || 0, left: parseFloat(cs.paddingLeft) || 0 }
  probe.remove()
  return out
}

/** `collisionPadding` of every popup: 8 px from the edge of the screen plus the safe-area strips, so nothing sits under the status pill. */
export function safeCollisionPadding(gap = 8) {
  const s = readSafeInsets()
  return { top: gap + s.top, right: gap + s.right, bottom: gap + s.bottom, left: gap + s.left }
}

/** The width that counts for a fold or a turn: the layout width (stable under pinch zoom). Height is left out: the keyboard changes it. */
function screenShape() {
  return { width: document.documentElement.clientWidth }
}

/**
 * Closes an anchored popup (menu, select, popover, tooltip) when it can no longer be used (#1375):
 * - its trigger, having had a box, loses it (a header nav that goes `display: none` after a fold: the popup would jump to
 *   the top-left corner of the screen, still open);
 * - on a touch screen, the layout width changes (a fold, an unfold, a turn: each changes the width). A change of height alone
 *   (the keyboard) never closes it.
 * Wrap a root's `open`, `defaultOpen` and `onOpenChange` with it and pass the result on. The trigger is the element base-ui
 * marks `data-popup-open` while its popup is open.
 */
export function useDismiss<P extends OpenProps>(props: P): P {
  const { open, defaultOpen, onOpenChange, ...rest } = props
  const controlled = open !== undefined
  const [inner, setInner] = useState(!!defaultOpen)
  const isOpen = controlled ? !!open : inner
  const changeRef = useRef(onOpenChange)
  useEffect(() => { changeRef.current = onOpenChange })
  const set = useCallback((next: boolean, details: never) => {
    if (!controlled) setInner(next)
    changeRef.current?.(next, details)
  }, [controlled])

  useEffect(() => {
    if (!isOpen || typeof window === 'undefined') return
    const coarse = window.matchMedia?.('(pointer: coarse)').matches ?? false
    const start = screenShape()
    let hadBox = false
    let frame = 0
    let observed: Element[] = []
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => schedule())
    const close = () => {
      const event = new Event('fold')
      const details: DismissDetails = { reason: 'fold', event, cancel: () => undefined, allowPropagation: () => undefined, isCanceled: false, isPropagationAllowed: false }
      set(false, details as never)
    }
    const check = () => {
      frame = 0
      if (coarse) {
        const now = screenShape()
        if (now.width !== start.width) { close(); return }
      }
      const triggers = [...document.querySelectorAll('[data-popup-open]')]
      if (triggers.length === 0) return
      for (const t of triggers) if (!observed.includes(t)) { ro?.observe(t); observed.push(t) }
      const visible = triggers.some((t) => t.getClientRects().length > 0)
      if (visible) hadBox = true
      else if (hadBox) close()
    }
    function schedule() { if (!frame) frame = requestAnimationFrame(check) }
    schedule()
    window.addEventListener('resize', schedule)
    window.addEventListener('orientationchange', schedule)
    window.visualViewport?.addEventListener('resize', schedule)
    return () => {
      if (frame) cancelAnimationFrame(frame)
      ro?.disconnect()
      observed = []
      window.removeEventListener('resize', schedule)
      window.removeEventListener('orientationchange', schedule)
      window.visualViewport?.removeEventListener('resize', schedule)
    }
  }, [isOpen, set])

  return { ...rest, open: isOpen, onOpenChange: set } as unknown as P
}
