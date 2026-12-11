import { cloneElement, isValidElement, useId, useState } from 'react'
import { createPortal } from 'react-dom'
import type { ReactElement, ReactNode } from 'react'
import { cn } from 'cn'
import { useCoarsePointer } from '@/lib/media'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'

/**
 * Explains something a native `title` used to explain. A tooltip on hover/focus for a fine
 * pointer, a popover opened by a tap on a touch screen. Keyboard reachable (the wrapper takes
 * focus) and the text is always given to assistive technology through `aria-describedby`.
 */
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
  if (text == null || text === false || text === '') return <>{children}</>
  const common = {
    'aria-describedby': id,
    tabIndex: focusable ? 0 : undefined,
    'data-hint': '',
    className: cn('inline-flex max-w-full', className),
  }
  // the description lives in <body>, not beside the trigger: it must not become part of the text of a link or a cell around it
  const sr = typeof document === 'undefined' ? null : createPortal(<span id={id} hidden>{text}</span>, document.body)
  if (coarse && !focusable) {
    // inside a button, link or card: the tap belongs to the parent, so no popover here (the text still reaches assistive technology)
    return (
      <>
        <span {...common}>{children}</span>
        {sr}
      </>
    )
  }
  if (coarse) {
    return (
      <Popover open={open} onOpenChange={setOpen}>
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
      <Tooltip>
        <TooltipTrigger render={<span {...common} />}>{children}</TooltipTrigger>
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
