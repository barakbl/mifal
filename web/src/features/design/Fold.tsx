// #1503: what is settled sits behind one line with a count; opening it shows the whole list. Closed by default, but a part
// that holds a problem is opened by the caller (`open`). The children stay in the DOM.
import { useEffect, useState, type ReactNode } from 'react'
import { ChevronRightIcon } from 'lucide-react'
import { cn } from '@/lib/utils'

export function Fold({ summary, testId, tone, open: forced, className, children }: {
  summary: ReactNode
  testId: string
  /** `warn`: amber, for what is worth a look but stops nothing */
  tone?: 'warn'
  /** true: open now (a problem inside); the person can still close it */
  open?: boolean
  className?: string
  children: ReactNode
}) {
  const [open, setOpen] = useState(forced === true)
  useEffect(() => { if (forced === true) setOpen(true) }, [forced])
  return (
    <details
      data-testid={testId} open={open} onToggle={(e) => setOpen(e.currentTarget.open)}
      className={cn('group rounded-xl border text-sm', tone === 'warn' ? 'border-status-warn-text/30 bg-status-warn/10 text-status-warn-text' : 'bg-card', className)}
    >
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3.5 py-2.5 font-medium max-md:min-h-11 pointer-coarse:min-h-11 [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon className="size-4 shrink-0 transition-transform group-open:rotate-90" aria-hidden />
        <span className="min-w-0 flex-1 break-words">{summary}</span>
      </summary>
      <div className="space-y-2.5 px-3.5 pb-3.5">{children}</div>
    </details>
  )
}
