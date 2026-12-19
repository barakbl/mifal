import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { SendIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'
import { api } from '@/lib/api/client'
import type { RunSummary } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

export const SEND_BACK_MAX = 5000

/** The first line of the note after a failed merge: what failed, so the Coder (and the PR) say why. */
export function failureLine(failure: string | null | undefined): string {
  const text = failure?.trim().replace(/\s+/g, ' ')
  return text ? `The merge failed: ${text}` : ''
}

function SendBackForm({
  number, pr, failure, initialNote, onClose, onSent, onOpenRun,
}: { number: number; pr: number | null; failure?: string | null; initialNote?: string | null; onClose: () => void; onSent?: (run: RunSummary) => void; onOpenRun?: (run: RunSummary) => void }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const first = failureLine(failure)
  const [note, setNote] = useState(initialNote ? `${initialNote}\n\n` : first ? `${first}\n\n` : '')
  const send = useMutation({
    mutationFn: () => api.sendBack(repo, number, note.trim()),
    onSuccess: (run) => {
      toast.success(`Sent #${number} back to the Coder`, { description: `Run ${run.seq} is queued on the same branch.`,
        action: onOpenRun ? { label: 'Open run', onClick: () => onOpenRun(run) } : undefined,
      })
      void qc.invalidateQueries({ queryKey: ['repo', repo] })
      onSent?.(run)
      onClose()
    },
  })
  const empty = note.trim().length === 0
  const tooLong = note.trim().length > SEND_BACK_MAX
  return (
    <>
      <DialogHeader>
        <DialogTitle>Send #{number} back to the Coder</DialogTitle>
        <DialogDescription data-testid="send-back-explain">
          Starts a new run on the same branch{pr != null ? ` and PR #${pr}` : ' and PR'}. Nothing is reset and the PR stays open.
        </DialogDescription>
      </DialogHeader>
      <div className="flex flex-col gap-1.5">
        <label htmlFor="send-back-note" className="text-sm font-medium">Note for the Coder</label>
        <Textarea
          id="send-back-note"
          data-testid="send-back-note"
          value={note}
          rows={6}
          className="max-h-48 resize-none max-md:text-base"
          placeholder="What should change?"
          onChange={(e) => { setNote(e.target.value); send.reset() }}
        />
        <p className={cn("text-right text-xs tabular-nums", note.trim().length > SEND_BACK_MAX ? "text-status-fail-text" : "text-muted-foreground")} data-testid="send-back-count">
          {note.trim().length} / {SEND_BACK_MAX}
        </p>
        {send.isError && (
          <p role="alert" data-testid="send-back-error" className="text-sm text-status-fail">
            {send.error instanceof Error ? send.error.message : 'Could not send it back'}
          </p>
        )}
      </div>
      <DialogFooter>
        <Button variant="outline" className="max-md:h-11" onClick={onClose}>Cancel</Button>
        <Button className="max-md:h-11" data-testid="send-back-confirm" disabled={empty || tooLong || send.isPending} onClick={() => send.mutate()}>
          <SendIcon /> Send back
        </Button>
      </DialogFooter>
    </>
  )
}

/** "Send back to Coder": a required note, then a feedback run on the same branch and PR. */
export function SendBackDialog({
  number, pr, failure, initialNote, onClose, onSent, onOpenRun,
}: {
  /** the task; null = closed */
  number: number | null
  pr: number | null
  /** the failed merge stage's summary: the first line of the note */
  failure?: string | null
  /** the findings a run that used up its review rounds left: the note starts with them (One more round) */
  initialNote?: string | null
  onClose: () => void
  onSent?: (run: RunSummary) => void
  /** adds an "Open run" action to the toast (where the caller does not switch to the new run itself) */
  onOpenRun?: (run: RunSummary) => void
}) {
  return (
    <Dialog open={number != null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="send-back-dialog">
        {number != null && <SendBackForm key={number} number={number} pr={pr} failure={failure} initialNote={initialNote} onClose={onClose} onSent={onSent} onOpenRun={onOpenRun} />}
      </DialogContent>
    </Dialog>
  )
}
