import { cloneElement, isValidElement, useCallback, useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { PointerEvent as ReactPointerEvent, ReactElement, ReactNode } from 'react'
import { cn } from 'cn'
import { useCoarsePointer } from '@/lib/media'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'

export const LONG_PRESS_MS = 450
const LONG_PRESS_SLOP = 8

/**
 * Long-press on a touch screen: calls `onLong` after the finger rests for LONG_PRESS_MS. A move past the
 * slop (a scroll) or a lift cancels it. After a long press the click that follows the lift is swallowed, so
 * the card or link around the trigger does not open.
 */
function useLongPress(onLong: () => void) {
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const start = useRef<{ x: number; y: number } | null>(null)
  const unblock = useRef<(() => void) | null>(null)
  const cancel = useCallback(() => {
    if (timer.current != null) clearTimeout(timer.current)
    timer.current = null
    start.current = null
  }, [])
  useEffect(() => () => { cancel(); unblock.current?.() }, [cancel])
  const swallowNextClick = () => {
    unblock.current?.()
    const onClick = (e: Event) => { e.stopPropagation(); e.preventDefault(); off() }
    const onDown = () => off()
    const off = () => {
      window.removeEventListener('click', onClick, true)
      window.removeEventListener('pointerdown', onDown, true)
      unblock.current = null
    }
    window.addEventListener('click', onClick, true)
    window.addEventListener('pointerdown', onDown, true)
    unblock.current = off
  }
  return {
    onPointerDown: (e: ReactPointerEvent) => {
      if (e.pointerType === 'mouse') return
      cancel()
      start.current = { x: e.clientX, y: e.clientY }
      timer.current = setTimeout(() => {
        timer.current = null
        swallowNextClick()
        onLong()
      }, LONG_PRESS_MS)
    },
    onPointerMove: (e: ReactPointerEvent) => {
      const s = start.current
      if (s && Math.hypot(e.clientX - s.x, e.clientY - s.y) > LONG_PRESS_SLOP) cancel()
    },
    onPointerUp: cancel,
    onPointerCancel: cancel,
    onContextMenu: (e: { preventDefault: () => void }) => e.preventDefault(),
  }
}

/**
 * Explains something a native `title` used to explain. A tooltip on hover/focus for a fine
 * pointer. On a touch screen a standalone hint (`focusable`) opens a popover by a tap; a hint inside a
 * card, link or button (`focusable={false}`) opens by a long-press, so a plain tap still reaches the
 * parent. Keyboard reachable (the wrapper takes focus) and the text is always given to assistive
 * technology through `aria-describedby`.
 */
/** One hint open at a time: opening a hint closes the one that is open (hover, focus, tap and long-press alike). */
let activeClose: (() => void) | null = null
function claimOpen(close: () => void) {
  if (activeClose && activeClose !== close) activeClose()
  activeClose = close
}
function releaseOpen(close: () => void) {
  if (activeClose === close) activeClose = null
}

/** Closes `close` when the page or any scroller (the board) scrolls, while `active`. */
function useCloseOnScroll(active: boolean, close: () => void) {
  useEffect(() => {
    if (!active) return
    window.addEventListener('scroll', close, { capture: true, passive: true })
    return () => window.removeEventListener('scroll', close, true)
  }, [active, close])
}

/**
 * Keyboard route for a hint that sits in a link or button (`focusable={false}`): keyboard focus (`:focus-visible`)
 * on the wrapper, or on an interactive element inside it, opens the tooltip; blur or Escape closes it. Focus on
 * anything around the wrapper (the card, the board) never opens it.
 */
function useOwnFocusOpen(wrapper: HTMLElement | null, enabled: boolean, claim: () => void) {
  const [open, setOpen] = useState(false)
  const claimRef = useRef(claim)
  useEffect(() => { claimRef.current = claim })
  useEffect(() => {
    if (!wrapper || !enabled) return
    // a click or tap also focuses the control: only focus that did not come from a pointer is keyboard focus
    let pointer = false
    const onPointerDown = () => { pointer = true }
    const own = (t: EventTarget | null) =>
      t instanceof HTMLElement && (t === wrapper || (wrapper.contains(t) && t.matches('a[href], button, [role="button"], [tabindex]')))
    const keyboard = (t: HTMLElement) => {
      if (pointer) return false
      // jsdom does not match :focus-visible for focus() calls: trust the pointer flag there (base-ui does the same)
      if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent)) return true
      try { return t.matches(':focus-visible') } catch { return true }
    }
    const onFocusIn = (e: FocusEvent) => {
      if (!own(e.target) || !keyboard(e.target as HTMLElement)) return
      claimRef.current()
      setOpen(true)
    }
    const onFocusOut = () => { pointer = false; setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    wrapper.addEventListener('pointerdown', onPointerDown, true)
    wrapper.addEventListener('focusin', onFocusIn)
    wrapper.addEventListener('focusout', onFocusOut)
    wrapper.addEventListener('keydown', onKey)
    return () => {
      wrapper.removeEventListener('pointerdown', onPointerDown, true)
      wrapper.removeEventListener('focusin', onFocusIn)
      wrapper.removeEventListener('focusout', onFocusOut)
      wrapper.removeEventListener('keydown', onKey)
      setOpen(false)
    }
  }, [wrapper, enabled])
  return [open, setOpen] as const
}

export function Hint({
  text,
  children,
  className,
  side = 'top',
  focusable = true,
}: {
  text: ReactNode
  children: ReactNode
  className?: string
  side?: 'top' | 'bottom' | 'left' | 'right'
  /** false when the hint sits inside a button or link (no second tab stop; on touch the tap goes to the parent and no popover opens) */
  focusable?: boolean
}) {
  const coarse = useCoarsePointer()
  const id = useId()
  const [open, setOpen] = useState(false)
  const [wrapper, setWrapper] = useState<HTMLElement | null>(null)
  const [hoverOpen, setHoverOpen] = useState(false)
  const claim = () => claimOpen(closeAll)
  const press = useLongPress(() => { claim(); setOpen(true) })
  const [focusOpen, setFocusOpen] = useOwnFocusOpen(wrapper, !focusable && !coarse, claim)
  const closeAll = useCallback(() => { setOpen(false); setHoverOpen(false); setFocusOpen(false) }, [setFocusOpen])
  const anyOpen = open || hoverOpen || focusOpen
  useCloseOnScroll(anyOpen, closeAll)
  useEffect(() => () => releaseOpen(closeAll), [closeAll])
  if (text == null || text === false || text === '') return <>{children}</>
  const common = {
    'aria-describedby': id,
    tabIndex: focusable ? 0 : undefined,
    'data-hint': '',
    // a disabled button swallows pointer events: let the wrapper take the press so the hint still opens
    className: cn('inline-flex max-w-full min-w-0 [&>button:disabled]:pointer-events-none', className),
  }
  // the description lives in <body>, not beside the trigger: it must not become part of the text of a link or a cell around it
  const sr = typeof document === 'undefined' ? null : createPortal(<span id={id} hidden>{text}</span>, document.body)
  if (coarse && !focusable) {
    // inside a button, link or card: a tap belongs to the parent; a long-press shows the hint
    return (
      <Popover open={open} onOpenChange={(o) => { if (!o) setOpen(false) }}>
        <PopoverTrigger
          nativeButton={false}
          render={<span {...common} {...press} data-long-press="" style={{ WebkitTouchCallout: 'none', userSelect: 'none' }} />}
        >
          {children}
        </PopoverTrigger>
        {sr}
        <PopoverContent side={side} className="w-auto max-w-[min(20rem,90vw)] text-xs" data-testid="hint-popover">
          {text}
        </PopoverContent>
      </Popover>
    )
  }
  if (coarse) {
    return (
      <Popover open={open} onOpenChange={(o) => { if (o) claim(); setOpen(o) }}>
        <PopoverTrigger
          nativeButton={false}
          render={<span role="button" {...common} />}
          onClick={(e) => { e.stopPropagation(); e.preventDefault() }}
        >
          {children}
        </PopoverTrigger>
        {sr}
        <PopoverContent side={side} className="w-auto max-w-[min(20rem,90vw)] text-xs" data-testid="hint-popover">
          {text}
        </PopoverContent>
      </Popover>
    )
  }
  return (
    <>
      <Tooltip open={hoverOpen || focusOpen} onOpenChange={(o, details) => {
        // inside a card or link, only the hint's own control opens it on focus (useOwnFocusOpen), not base-ui's focus on the wrapper
        if (o && !focusable && details?.reason === 'trigger-focus') return
        if (o) claim()
        setHoverOpen(o)
      }}>
        <TooltipTrigger render={<span {...common} ref={setWrapper} />}>{children}</TooltipTrigger>
        <TooltipContent side={side}>{text}</TooltipContent>
      </Tooltip>
      {sr}
    </>
  )
}

/**
 * Wraps a control that may be disabled. With a `reason` the control is disabled-looking and the
 * reason opens on tap/focus (a disabled button swallows pointer events, so the wrapper takes
 * them). `inline` also prints the reason as a short line under the control.
 */
export function DisabledReason({
  reason,
  children,
  inline = false,
  className,
}: {
  reason?: ReactNode
  children: ReactElement
  inline?: boolean
  className?: string
}) {
  if (!reason) return children
  const child = isValidElement<{ className?: string }>(children)
    ? cloneElement(children, { className: cn(children.props.className, 'pointer-events-none') })
    : children
  return (
    <span className={cn('inline-flex max-w-full flex-col items-start gap-1', className)} data-disabled-reason="">
      <Hint text={reason}>
        {child}
      </Hint>
      {inline && <span className="text-xs text-muted-foreground">{reason}</span>}
    </span>
  )
}
