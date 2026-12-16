// "Before Finish": what is still missing, always visible. Each item links to the step where it is fixed.
import { useState } from 'react'
import { CheckIcon, ChevronDownIcon, ClockIcon, TriangleAlertIcon } from 'lucide-react'
import { Link } from 'react-router'
import { cn } from '@/lib/utils'
import type { ChecklistItem } from './studioSteps'

export function FinishChecklist({ items, hrefFor }: { items: ChecklistItem[]; hrefFor: (item: ChecklistItem) => string }) {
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
              <Link
                to={hrefFor(it)} data-action="nav" data-testid={`cl-${it.id}`} data-done={it.done} data-pending={it.pending ?? false}
                className="cl-item flex min-h-11 items-center gap-2 rounded-lg px-1.5 py-1.5 text-sm outline-none hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring md:min-h-9"
              >
                {it.done
                  ? <CheckIcon className="size-4 shrink-0 text-status-ok-text" aria-hidden />
                  : it.pending
                    ? <ClockIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                    : <TriangleAlertIcon className="size-4 shrink-0 text-status-warn-text" aria-hidden />}
                <span className="min-w-0 flex-1">{it.label}</span>
                {!it.done && !it.pending && <span className="shrink-0 text-xs font-medium text-brand">Fix ›</span>}
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </aside>
  )
}
