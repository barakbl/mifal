import { Hint } from '@/components/hint'
import { AlertTriangleIcon, BotIcon, CheckCircle2Icon, EyeIcon, HandIcon, MailIcon, PencilIcon, SearchIcon, Undo2Icon, WrenchIcon, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import type { ManagerEvent } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { KIND_LABEL, canUndo, formatUsd } from './lib'

const ICON: Record<string, LucideIcon> = {
  detected: EyeIcon,
  decision: BotIcon,
  action: WrenchIcon,
  owner_choice: HandIcon,
  undo: Undo2Icon,
  resolved: CheckCircle2Icon,
  error: AlertTriangleIcon,
  draft: PencilIcon,
  digest: MailIcon,
}

const TONE: Record<string, string> = {
  action: 'bg-status-ok/12 text-status-ok-text',
  owner_choice: 'bg-muted text-foreground',
  error: 'bg-destructive/10 text-destructive',
  resolved: 'bg-muted text-muted-foreground',
}

/** One entry of the timeline: what happened, to which ticket, why, with what model and cost, and Undo where it is available. */
export function EventRow({ e, highlighted, undoing, onUndo }: { e: ManagerEvent; highlighted?: boolean; undoing?: boolean; onUndo: (id: number) => void }) {
  const Icon = ICON[e.kind] ?? SearchIcon
  const options = e.data.options ?? []
  const cause = e.data.kind
  const model = e.data.model
  const cost = e.data.cost_usd
  return (
    <li
      id={`event-${e.id}`}
      data-testid="manager-event"
      data-kind={e.kind}
      data-highlighted={highlighted ? 'true' : undefined}
      aria-current={highlighted ? 'true' : undefined}
      className={cn('flex flex-col gap-2 px-3 py-3 transition-shadow sm:flex-row sm:items-start sm:gap-3 sm:px-4', highlighted && 'bg-accent/60 ring-2 ring-ring/40 ring-inset')}
    >
      <div className="flex shrink-0 items-center gap-2 sm:w-40">
        <span aria-hidden className={cn('grid size-7 place-items-center rounded-full', TONE[e.kind] ?? 'bg-muted text-muted-foreground')}>
          <Icon className="size-3.5" />
        </span>
        <span className="text-xs font-medium">{KIND_LABEL[e.kind] ?? e.kind}</span>
        <Hint text={new Date(e.at).toLocaleString()}><time dateTime={e.at} className="ml-auto text-xs text-muted-foreground tabular-nums sm:hidden">
          {formatRelative(e.at)}
        </time></Hint>
      </div>
      <div className="min-w-0 flex-1 space-y-1">
        <p className="text-sm break-words">{e.text}</p>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
          {e.ticket != null &&
            (e.link.startsWith('/') ? (
              <Link to={e.link} className="font-medium text-foreground underline-offset-2 hover:underline touch-target-inline" data-testid="manager-event-ticket">#{e.ticket}</Link>
            ) : (
              <span className="font-medium text-foreground" data-testid="manager-event-ticket">#{e.ticket}</span>
            ))}
          {cause && <span data-testid="manager-event-cause">cause: {cause}</span>}
          {model && <span data-testid="manager-event-model">{model}</span>}
          {typeof cost === 'number' && <span className="tabular-nums" data-testid="manager-event-cost">{formatUsd(cost)}</span>}
          {e.data.undone != null && (
            <span className="rounded-full bg-muted px-2 py-0.5 font-medium text-muted-foreground" data-testid="manager-event-undone">Undone</span>
          )}
          <span role="status" className="sr-only">{e.data.undone != null ? 'Undone' : ''}</span>
        </p>
        {e.kind === 'decision' && (e.data.analysis || options.length > 0) && (
          <details className="text-sm">
            <summary className="cursor-pointer text-xs text-muted-foreground select-none max-md:py-2">Analysis and options</summary>
            {e.data.analysis && <p className="mt-1 break-words whitespace-pre-wrap">{e.data.analysis}</p>}
            <ol className="mt-1 list-decimal space-y-0.5 pl-5">
              {options.map((o, i) => (
                <li key={i} className={cn(i === e.data.recommended && 'font-medium')}>
                  {o.label}
                  {i === e.data.recommended && ' (recommended)'}
                  {o.why && <span className="font-normal text-muted-foreground">: {o.why}</span>}
                </li>
              ))}
            </ol>
          </details>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-2 sm:flex-col sm:items-end">
        <Hint text={new Date(e.at).toLocaleString()}><time dateTime={e.at} className="hidden text-xs text-muted-foreground tabular-nums sm:block">
          {formatRelative(e.at)}
        </time></Hint>
        {canUndo(e) && (
          <Button
            type="button" variant="outline" size="sm" disabled={undoing} data-testid="manager-event-undo"
            aria-label={`Undo: ${e.text}`} onClick={() => onUndo(e.id)} className="max-md:h-11 max-md:w-full"
          >
            <Undo2Icon /> Undo
          </Button>
        )}
      </div>
    </li>
  )
}
