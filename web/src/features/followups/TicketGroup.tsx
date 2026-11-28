import { memo, useEffect, useRef, useState } from 'react'
import { ChevronRightIcon, ExternalLinkIcon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import { FollowUpCard, ImpactBadge, type CardProps } from './FollowUpCard'
import { firstIds, type TicketGroupData } from './grouping'

/** Items shown before "Show N more" in a large group. */
export const GROUP_PREVIEW = 3

type Shared = Pick<CardProps, 'repo' | 'onClose' | 'onCreate' | 'onSelect'>

interface Props extends Shared {
  group: TicketGroupData
  selected: ReadonlySet<number>
  locked: ReadonlySet<number>
  onSelectMany: (ids: number[], on: boolean) => void
}

function Group({ group, selected, locked, onSelectMany, ...card }: Props) {
  const [open, setOpen] = useState(true)
  const [all, setAll] = useState(false)
  const box = useRef<HTMLInputElement>(null)
  const chosen = group.ids.filter((id) => selected.has(id)).length
  useEffect(() => { if (box.current) box.current.indeterminate = chosen > 0 && chosen < group.count }, [chosen, group.count])
  const shown = all ? null : firstIds(group, GROUP_PREVIEW)
  const hidden = shown ? group.count - shown.size : 0
  const bodyId = `fu-group-${group.ticket}`
  const label = group.title ? `#${group.ticket} ${group.title}` : `Ticket #${group.ticket}`
  return (
    <section data-testid="follow-up-group" aria-label={label} className="rounded-2xl border bg-muted/20">
      <header className="flex items-start gap-3 p-3 sm:p-4">
        <input
          ref={box}
          type="checkbox"
          className="mt-1.5 size-4 shrink-0 cursor-pointer accent-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring max-md:size-5"
          aria-label={`Select all in ${label}`}
          checked={chosen === group.count}
          onChange={(e) => onSelectMany(group.ids.filter((id) => !locked.has(id)), e.target.checked)}
        />
        <button
          type="button"
          className="flex min-w-0 flex-1 items-start gap-2 rounded-md text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring max-md:min-h-11"
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpen((o) => !o)}
        >
          <ChevronRightIcon className={cn('mt-1 size-4 shrink-0 transition-transform', open && 'rotate-90')} aria-hidden />
          <span className="min-w-0 flex-1">
            <span className="block font-semibold break-words" data-testid="group-title">
              <span className="font-mono text-muted-foreground">#{group.ticket}</span>{group.title ? ` ${group.title}` : ''}
            </span>
            <span className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <Badge variant="secondary" data-testid="group-count">{group.count} {group.count === 1 ? 'item' : 'items'}</Badge>
              <span data-testid="group-impact"><ImpactBadge impact={group.best.impact} /></span>
            </span>
          </span>
        </button>
        {group.prUrl && (
          <a href={group.prUrl} target="_blank" rel="noopener noreferrer" data-testid="group-pr" className="inline-flex shrink-0 items-center gap-1 rounded-sm text-xs underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-ring max-md:min-h-11">
            PR<ExternalLinkIcon className="size-3" aria-hidden /><span className="sr-only">(opens on GitHub)</span>
          </a>
        )}
      </header>
      {open && (
        <div id={bodyId} className="space-y-3 px-3 pb-3 sm:px-4 sm:pb-4">
          {group.runs.map((run) => {
            const items = shown ? run.items.filter((it) => shown.has(it.id)) : run.items
            if (items.length === 0) return null
            return (
              <div key={run.seq} data-testid="follow-up-run-group">
                <h3 className="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">run {run.seq}</h3>
                <ul className="space-y-2">
                  {items.map((it) => (
                    <FollowUpCard key={it.id} item={it} selected={selected.has(it.id)} locked={locked.has(it.id)} {...card} />
                  ))}
                </ul>
              </div>
            )
          })}
          {hidden > 0 && (
            <button
              type="button"
              data-testid="group-show-more"
              className="rounded-md px-1 py-1 text-sm font-medium text-primary underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-ring max-md:min-h-11"
              onClick={() => setAll(true)}
            >
              Show {hidden} more
            </button>
          )}
        </div>
      )}
    </section>
  )
}

export const TicketGroup = memo(Group)
