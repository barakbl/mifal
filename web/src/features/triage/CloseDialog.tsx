import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import type { CloseReason, CloseRequest } from '@/lib/api/types'

const REASONS: { id: CloseReason; label: string; hint: string }[] = [
  { id: 'not_planned', label: 'Not planned', hint: 'Will not be done' },
  { id: 'completed', label: 'Completed', hint: 'Already done' },
  { id: 'duplicate', label: 'Duplicate', hint: 'Same as another ticket' },
]

/** Builds the request body from the form: the duplicate number only goes with the reason Duplicate. */
export function closeBody(reason: CloseReason, comment: string, duplicateOf: string): CloseRequest {
  const n = Number.parseInt(duplicateOf.replace('#', ''), 10)
  return {
    reason,
    comment: comment.trim() || null,
    duplicate_of: reason === 'duplicate' && Number.isInteger(n) && n > 0 ? n : null,
  }
}

function Form({ title, count, pending, error, onConfirm, onCancel }: {
  title: string
  count: number
  pending: boolean
  error: string | null
  onConfirm: (body: CloseRequest) => void
  onCancel: () => void
}) {
  const [reason, setReason] = useState<CloseReason>('not_planned')
  const [comment, setComment] = useState('')
  const [duplicateOf, setDuplicateOf] = useState('')
  const bad = duplicateOf.trim() !== '' && closeBody('duplicate', '', duplicateOf).duplicate_of === null
  const submit = () => { if (!pending && !bad) onConfirm(closeBody(reason, comment, duplicateOf)) }

  return (
    <div
      onKeyDown={(e) => {
        if (e.key !== 'Enter' || e.nativeEvent.isComposing) return
        const tag = (e.target as HTMLElement).tagName
        if (tag === 'BUTTON') return // Enter on Cancel or the X is theirs
        if (tag === 'TEXTAREA' && !(e.metaKey || e.ctrlKey)) return // a new line
        e.preventDefault()
        submit()
      }}
      className="grid gap-4"
    >
      <DialogHeader>
        <DialogTitle>{count > 1 ? `Close ${count} tickets` : 'Close ticket'}</DialogTitle>
        <DialogDescription className="break-words">
          {count > 1 ? `They are closed on GitHub: ${title}` : `#${title} is closed on GitHub and leaves Triage. You can undo it for 10 minutes.`}
        </DialogDescription>
      </DialogHeader>
      <fieldset className="grid gap-1.5" disabled={pending}>
        <legend className="mb-1 text-xs font-medium text-muted-foreground">Reason</legend>
        <div role="radiogroup" aria-label="Reason" className="grid gap-1.5">
          {REASONS.filter((r) => count === 1 || r.id !== 'duplicate').map((r) => (
            <label key={r.id} className="flex min-h-9 cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-1.5 has-[:checked]:border-ring has-[:checked]:bg-muted/50 max-md:min-h-11">
              <input type="radio" name="close-reason" value={r.id} checked={reason === r.id} onChange={() => setReason(r.id)} className="accent-[var(--brand)]" />
              <span className="text-sm font-medium">{r.label}</span>
              <span className="text-xs text-muted-foreground">{r.hint}</span>
            </label>
          ))}
        </div>
      </fieldset>
      {reason === 'duplicate' && (
        <label className="grid gap-1 text-xs font-medium text-muted-foreground">
          Duplicate of
          <input
            data-testid="close-duplicate-of" inputMode="numeric" placeholder="#123" value={duplicateOf} disabled={pending}
            aria-invalid={bad || undefined} aria-describedby={bad ? 'close-duplicate-help' : undefined}
            onChange={(e) => setDuplicateOf(e.target.value)}
            className="h-9 rounded-lg border border-input bg-background px-2.5 text-sm text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11"
          />
          {bad && <span id="close-duplicate-help" data-testid="close-duplicate-help" className="text-xs text-status-fail-text">Enter a ticket number like #123</span>}
        </label>
      )}
      <label className="grid gap-1 text-xs font-medium text-muted-foreground">
        Comment (optional)
        <Textarea
          data-testid="close-comment" rows={3} placeholder="Why we close it" value={comment} disabled={pending}
          onChange={(e) => setComment(e.target.value)} maxLength={2000}
        />
      </label>
      {error && (
        <p role="alert" data-testid="close-error" className="break-words rounded-md bg-destructive/10 px-2.5 py-1.5 text-xs text-status-fail-text">{error}</p>
      )}
      <DialogFooter>
        <Button type="button" variant="outline" disabled={pending} onClick={onCancel} className="max-md:h-11">Cancel</Button>
        <Button type="button" data-testid="close-confirm" disabled={pending || bad} onClick={submit} className="max-md:h-11">
          {pending ? 'Closing…' : 'Close ticket'}
        </Button>
      </DialogFooter>
    </div>
  )
}

/**
 * Close one or several untriaged tickets on GitHub: a reason (Not planned by default), an optional comment and, for
 * Duplicate, the ticket it repeats. Enter confirms (Ctrl/Cmd+Enter inside the comment). The error stays in the dialog.
 */
export function CloseDialog(p: {
  open: boolean
  /** the ticket number (one) or a short list of numbers (several) */
  title: string
  count: number
  pending: boolean
  error: string | null
  onConfirm: (body: CloseRequest) => void
  onCancel: () => void
}) {
  return (
    <Dialog open={p.open} onOpenChange={(o) => { if (!o && !p.pending) p.onCancel() }}>
      <DialogContent data-testid="close-dialog" showCloseButton={false}>
        {p.open && <Form title={p.title} count={p.count} pending={p.pending} error={p.error} onConfirm={p.onConfirm} onCancel={p.onCancel} />}
      </DialogContent>
    </Dialog>
  )
}
