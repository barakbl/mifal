// Two short lines of the Approve step and the Finish popup (#1413): approved changes that wait for Apply, and what the last
// approval dropped (with Undo).
import { CheckCircle2Icon, Loader2Icon, Undo2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DisabledReason } from '@/components/hint'
import type { DroppedChanges } from '@/lib/api/types'

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

export function ApplyFirst({ count, why, pending, onApply }: { count: number; why: string | null; pending: boolean; onApply: () => void }) {
  return (
    <div data-testid="apply-first" role="status" className="flex flex-wrap items-center gap-2 rounded-lg border border-status-warn-text/30 bg-status-warn/10 p-3">
      <p className="min-w-0 flex-1 break-words text-sm [overflow-wrap:anywhere]">
        {plural(count, 'change you approved is', 'changes you approved are')} not in the demo yet. Apply {count === 1 ? 'it' : 'them'} first.
      </p>
      <DisabledReason reason={why}>
        <Button className="max-md:h-11 max-md:w-full" data-testid="apply-first-button" disabled={why !== null || pending} onClick={onApply}>
          {pending ? <Loader2Icon className="animate-spin" /> : <CheckCircle2Icon />} Apply {plural(count, 'change', 'changes')}
        </Button>
      </DisabledReason>
    </div>
  )
}

export function DroppedLine({ dropped, why, pending, onUndo }: { dropped: DroppedChanges; why: string | null; pending: boolean; onUndo: () => void }) {
  return (
    <div data-testid="dropped-line" role="status" className="flex flex-wrap items-center gap-2 rounded-lg border bg-muted/40 p-3">
      <p className="min-w-0 flex-1 break-words text-sm [overflow-wrap:anywhere]">{plural(dropped.count, 'change was', 'changes were')} dropped ({dropped.screens.join(', ')}).</p>
      <DisabledReason reason={why}>
        <Button variant="outline" className="max-md:h-11 max-md:w-full" data-testid="dropped-undo" disabled={why !== null || pending} onClick={onUndo}>
          {pending ? <Loader2Icon className="animate-spin" /> : <Undo2Icon />} Undo
        </Button>
      </DisabledReason>
    </div>
  )
}
