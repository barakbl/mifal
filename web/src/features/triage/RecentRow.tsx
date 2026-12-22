import { DisabledReason, Hint } from '@/components/hint'
import { GitBranchIcon, LayersIcon, LoaderCircleIcon, RotateCwIcon, TriangleAlertIcon, Undo2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { RecentTriage } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { useUndoTriage } from './hooks'
import { minutesLeft, UNDO_MINUTES, undoDeadline, undoErrorCopy } from './lib'

const PRIORITY_LABEL: Record<string, string> = { low: 'Low', normal: 'Normal', high: 'High' }

const VIA_LABEL: Record<string, string> = { board: 'board', run: 'run', github: 'GitHub', closed: 'closed from Triage' }

const VIA_NOTE: Record<string, string> = { board: 'Decided on the board', run: 'Decided by a run', github: 'Decided on GitHub' }

function Pill({ children, title, className }: { children: React.ReactNode; title?: string; className?: string }) {
  return <Hint text={title}><span className={cn('inline-flex h-5 max-w-full min-w-0 items-center gap-1 rounded-full bg-muted px-2 text-xs font-medium text-foreground/80', className)}>{children}</span></Hint>
}

/**
 * One recently triaged ticket: what it became, and ONE full-width control under it that is always there, so rows
 * look alike (a row decided elsewhere has a note instead): Undo with a live "N min left", Undoing…, Retry undo, or (window over / ticket moved on) a disabled
 * control that says why.
 */
export function RecentRow({ item, repoName, now, fetchedAt }: { item: RecentTriage; repoName: string; now: number; fetchedAt: number }) {
  const undo = useUndoTriage()
  // the tick can predate the fetch that just arrived: never count from before the list was fresh
  const left = minutesLeft(undoDeadline(item, fetchedAt), Math.max(now, fetchedAt))
  const live = item.undo_available && left > 0
  const failed = undo.isError
  const expired = item.undo_available ? left === 0 : item.seconds_left <= 0

  let control: React.ReactNode
  if (item.ready) {
    control = <p data-testid="recent-no-undo" className="text-xs text-muted-foreground">In Ready, a run has started: it can't be undone</p>
  } else if (item.via && item.via !== 'closed') {
    control = <p data-testid="recent-no-undo" className="text-xs text-muted-foreground">{VIA_NOTE[item.via] ?? 'Decided elsewhere'}, nothing to undo</p>
  } else if (undo.isPending) {
    control = <Button data-testid="undo-button" variant="outline" disabled aria-busy="true" className="w-full max-md:h-11"><LoaderCircleIcon className="animate-spin" aria-hidden />Undoing…</Button>
  } else if (live) {
    control = (
      <Button data-testid="undo-button" variant="outline" className="w-full justify-between max-md:h-11" onClick={() => undo.mutate({ repo: item.repo, number: item.number })}>
        <span className="inline-flex items-center gap-1.5">{failed ? <RotateCwIcon aria-hidden /> : <Undo2Icon aria-hidden />}{failed ? 'Retry undo' : 'Undo'}</span>
        <span data-testid="undo-left" className="text-xs font-normal text-muted-foreground tabular-nums">{left} min left</span>
      </Button>
    )
  } else {
    control = (
      <DisabledReason reason={item.undo_blocked} className="w-full">
        <Button data-testid="undo-button" variant="outline" disabled className="w-full justify-between max-md:h-11">
          <span>{expired ? 'Undo expired' : 'Moved on'}</span>
          <span className="text-xs font-normal text-muted-foreground">{expired ? `${UNDO_MINUTES} min window over` : 'cannot be undone'}</span>
        </Button>
      </DisabledReason>
    )
  }

  return (
    <li data-testid="recent-row" data-state={item.via && item.via !== 'closed' ? 'closed' : undo.isPending ? 'undoing' : failed ? 'failed' : live ? 'undoable' : 'closed'} className="flex flex-col gap-2.5 px-3 py-3 sm:px-4">
      <div className="min-w-0">
        <p className="truncate text-sm font-medium"><Hint className="block min-w-0 truncate" text={item.title}>{item.title}</Hint></p>
        <p className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
          <span className="inline-flex min-w-0 items-center gap-1"><GitBranchIcon className="size-3 shrink-0" aria-hidden /><span className="truncate">{repoName}</span></span>
          <span>#{item.number}</span>
          <span>{item.via === 'closed' ? 'closed' : 'triaged'} {formatRelative(item.triaged_at, now)}</span>
          {item.via && <span data-testid="recent-via" className="font-medium text-foreground/80">{item.via === 'closed' ? VIA_LABEL.closed : `via ${VIA_LABEL[item.via]}`}</span>}
        </p>
        <div className="mt-1.5 flex min-w-0 flex-wrap gap-1.5">
          {item.board && <Hint text={item.board}><Pill><LayersIcon className="size-3 shrink-0" aria-hidden /><span className="truncate">{item.board}</span></Pill></Hint>}
          {item.priority && <Pill>{PRIORITY_LABEL[item.priority] ?? item.priority}</Pill>}
          {item.labels.slice(0, 2).map((l) => <Hint key={l} text={l}><Pill><span className="truncate">{l}</span></Pill></Hint>)}
          {item.labels.length > 2 && <Hint text={item.labels.slice(2).join(', ')}><Pill>+{item.labels.length - 2} more</Pill></Hint>}
        </div>
      </div>
      {failed && (
        <p role="alert" data-testid="undo-error" className="flex items-start gap-1.5 rounded-md bg-destructive/10 px-2.5 py-1.5 text-xs text-status-fail-text">
          <TriangleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden />
          <span>Undo failed. {undoErrorCopy(undo.error)}</span>
        </p>
      )}
      {control}
    </li>
  )
}
