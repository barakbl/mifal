// "Before Finish": what is still missing, always visible. Each item links to the step where it is fixed.
import { useState } from 'react'
import { CheckIcon, ChevronDownIcon, ClockIcon, TriangleAlertIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { ChecklistItem, FocusTarget } from './studioSteps'

const ROW = 'cl-item flex min-h-11 items-center gap-2 rounded-lg px-1.5 py-1.5 text-sm outline-none md:min-h-9'

/** `hrefFor` is the real link (open in a new tab); a plain click calls `onGo`, which also scrolls and highlights the target. */
export function FinishChecklist({ items, hrefFor, onGo }: {
  items: ChecklistItem[]; hrefFor: (target: FocusTarget) => string; onGo: (target: FocusTarget) => void
}) {
  const missing = items.filter((i) => !i.done)
  const [open, setOpen] = useState(false)
  return (
    <aside aria-label="Before Finish" data-testid="finish-checklist" data-tour="missing" data-complete={missing.length === 0} className="rounded-xl border bg-card">
      <button
        type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)}
        className="flex min-h-11 w-full items-center gap-2 px-3.5 py-2.5 text-left md:pointer-events-none"
      >
        <h2 className="text-sm font-semibold">Before Finish</h2>
        {missing.length > 0 && (
          <span data-testid="checklist-count" className="grid min-w-5 place-items-center rounded-full bg-status-warn/25 px-1.5 text-xs font-semibold tabular-nums text-status-warn-text">{missing.length}</span>
        )}
        <ChevronDownIcon className={cn('ml-auto size-4 text-muted-foreground transition-transform md:hidden', open && 'rotate-180')} aria-hidden />
      </button>
      <div className={cn('border-t px-2 py-2', !open && 'max-md:hidden')}>
        {missing.length === 0 && (
          <p data-testid="checklist-ready" className="flex items-center gap-2 px-1.5 pb-2 text-sm font-medium text-status-ok-text">
            <CheckIcon className="size-4" aria-hidden /> Everything is ready to finish
          </p>
        )}
        <ul className="space-y-0.5">
          {items.map((it) => (
            <li key={it.id}>
              {(() => {
                const icon = it.done
                  ? <CheckIcon className="size-4 shrink-0 text-status-ok-text" aria-hidden />
                  : it.pending
                    ? <ClockIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                    : <TriangleAlertIcon className="size-4 shrink-0 text-status-warn-text" aria-hidden />
                const attrs = { 'data-testid': `cl-${it.id}`, 'data-done': it.done, 'data-pending': it.pending ?? false }
                // nothing to fix (done, or still waiting for the screens): not a link
                if (!it.target) return <div {...attrs} className={ROW}>{icon}<span className="min-w-0 flex-1">{it.label}</span></div>
                const target = it.target
                return (
                  <a
                    href={hrefFor(target)} data-action="nav" {...attrs}
                    onClick={(e) => { if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return; e.preventDefault(); onGo(target) }}
                    className={cn(ROW, 'hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring')}
                  >
                    {icon}
                    <span className="min-w-0 flex-1">{it.label}</span>
                    <span className="shrink-0 text-xs font-medium text-brand">Fix ›</span>
                  </a>
                )
              })()}
            </li>
          ))}
        </ul>
      </div>
    </aside>
  )
}
