import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'

const MAX_REASON = 2000

/** "Close…" on a failed task: an optional reason (kept in the log history only), then the task is deleted. */
export function CloseTaskDialog({
  number, title, onClose, onConfirm,
}: { number: number | null; title?: string; onClose: () => void; onConfirm: (reason: string) => void }) {
  const [reason, setReason] = useState('')
  useEffect(() => { if (number != null) setReason('') }, [number])
  return (
    <Dialog open={number != null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="close-task-dialog">
        <DialogHeader>
          <DialogTitle>Close #{number}?</DialogTitle>
          <DialogDescription>
            “{title ?? 'This task'}” is deleted from the board for good. The GitHub issue is closed.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="close-reason" className="text-sm font-medium">Reason (optional)</label>
          <Textarea
            id="close-reason"
            data-testid="close-reason"
            value={reason}
            maxLength={MAX_REASON}
            placeholder="Why is this task being closed?"
            onChange={(e) => setReason(e.target.value)}
          />
        </div>
        <DialogFooter>
          <Button variant="outline" className="max-md:h-11" onClick={onClose}>Cancel</Button>
          <Button variant="destructive" className="max-md:h-11" data-testid="close-confirm" onClick={() => onConfirm(reason.trim())}>
            Close task
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
