import { Undo2Icon, XIcon } from 'lucide-react'
import { ABOVE_TAB_BAR } from '@/components/mobile-tab-bar'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { AppliedBatch, ApplyOutcome } from './hooks'
import { plural, UNDO_MINUTES } from './lib'

/**
 * What a bulk apply did, with one click to undo the whole batch. It stays until dismissed or until the undo window
 * of its batches has passed (no self-dismissing toast). Announced politely to screen readers.
 */
export function UndoBatchBar({ outcome, batches, undoing, undoError, onUndo, onDismiss }: {
  outcome: ApplyOutcome
  batches: AppliedBatch[]
  undoing: boolean
  undoError: string | null
  onUndo: () => void
  onDismiss: () => void
}) {
  const applied = batches.reduce((n, b) => n + b.numbers.length, 0)
  const notes = [
    ...outcome.skipped.map((s) => `#${s.number} skipped: ${s.reason}`),
    ...outcome.failed.map((f) => `${f.repo}: ${f.message}`),
  ]
  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="undo-batch-bar"
      className={cn('sticky bottom-3 z-30 mb-3 flex flex-col gap-2 rounded-xl border bg-popover p-3 text-sm shadow-lg ring-1 ring-foreground/5', ABOVE_TAB_BAR)}
    >
      <div className="flex items-center gap-2">
        <p className="min-w-0 flex-1 font-medium">
          {applied > 0 ? `${plural(applied, 'ticket')} triaged` : 'Nothing was triaged'}
        </p>
        {applied > 0 && (
          <Button data-testid="undo-all" size="sm" variant="outline" className="shrink-0 max-md:h-11" disabled={undoing} onClick={onUndo}>
            <Undo2Icon aria-hidden />{undoing ? 'Undoing…' : 'Undo all'}
          </Button>
        )}
        <Button data-testid="undo-batch-dismiss" size="icon-sm" variant="ghost" aria-label="Dismiss" className="shrink-0 max-md:size-11" onClick={onDismiss}><XIcon aria-hidden /></Button>
      </div>
      {applied > 0 && <p className="text-xs text-muted-foreground">Undo all works for {UNDO_MINUTES} minutes; each ticket also has Undo under Recently triaged.</p>}
      {undoError && <p role="alert" data-testid="undo-batch-error" className="text-xs text-status-fail-text">{undoError}</p>}
      {notes.length > 0 && (
        <ul data-testid="apply-notes" className="list-disc space-y-0.5 pl-4 text-xs text-muted-foreground">
          {notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
    </div>
  )
}
