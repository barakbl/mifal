import { Undo2Icon } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import type { ChallengeDetail } from '@/lib/api/types'
import { acceptLabel, dayLabel, doneByChallenger, hasNote } from '../lib'

export const EMPTY_REASON = 'error: a dismissal needs a reason. next: say why, e.g. "already decided"'

/** Accept, Dismiss with a required reason, Look closer and Undo. On a phone it is a bar fixed to the bottom of the screen. */
export function ActionsBar({ c, busy, dismissError, onAccept, onDismiss, onLook, onUndo, undoing }: {
  c: ChallengeDetail
  busy: boolean
  /** a refusal from the server for the reason (422), shown like the local one */
  dismissError: string | null
  onAccept: () => void
  onDismiss: (reason: string) => void
  onLook: () => void
  onUndo: () => void
  undoing: boolean
}) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const [refused, setRefused] = useState(false)
  const label = c.proposal_kind === 'ticket_draft' && !hasNote(c) ? null : acceptLabel(c)
  const canAct = c.state === 'your_call' || c.state === 'new' || c.state === 'testing'
  const canUndo = c.state === 'applied' && (c.proposal_kind === 'own_action' || Boolean(c.effect))
  const error = refused ? EMPTY_REASON : dismissError
  const submit = () => {
    if (!reason.trim()) { setRefused(true); return }
    setRefused(false)
    onDismiss(reason.trim())
  }
  const btn = 'max-md:h-11'
  return (
    <div
      data-testid="actions-bar"
      className="grid gap-3 max-lg:fixed max-lg:inset-x-0 max-lg:bottom-0 max-lg:z-30 max-lg:border-t max-lg:bg-background max-lg:max-h-[70dvh] max-lg:overflow-y-auto max-lg:p-3 max-md:bottom-[calc(3.5rem+env(safe-area-inset-bottom))] max-lg:shadow-[0_-4px_12px_rgb(0_0_0/0.06)]"
    >
      {open && canAct && (
        <div className="grid gap-2 rounded-xl border bg-card p-3 max-lg:order-first" data-testid="dismiss-form">
          <label htmlFor="dismiss-reason" className="text-sm font-medium">Why are you dismissing it?</label>
          <Textarea
            id="dismiss-reason" value={reason} rows={3} aria-invalid={Boolean(error)} aria-describedby={error ? 'dismiss-reason-error' : undefined}
            onChange={(e) => { setReason(e.target.value); setRefused(false) }} data-testid="dismiss-reason"
          />
          {error && <p id="dismiss-reason-error" role="alert" className="text-sm text-destructive" data-testid="dismiss-error">{error}</p>}
          <p className="text-xs text-muted-foreground">
            {c.target === 'owner' ? 'Kept as a ruling: this pattern is not raised again unless the facts change a lot.' : 'The reason is kept on the card.'}
          </p>
          <div className="flex gap-2">
            <Button type="button" variant="destructive" onClick={submit} disabled={busy} data-testid="dismiss-submit" className={btn}>Dismiss</Button>
            <Button type="button" variant="ghost" onClick={() => { setOpen(false); setRefused(false) }} className={btn}>Cancel</Button>
          </div>
        </div>
      )}
      {canAct && (
        <div className="grid gap-2">
          <div className="flex gap-2">
            {label && c.state === 'your_call' && <Button type="button" onClick={onAccept} disabled={busy} data-testid="accept" className={`${btn} max-lg:flex-1`}>{label}</Button>}
            <Button type="button" variant="outline" onClick={() => setOpen(true)} disabled={busy} data-testid="dismiss-open" className={`${btn} max-lg:flex-1`}>Dismiss…</Button>
            <Button type="button" variant="ghost" onClick={onLook} disabled={busy} data-testid="look-closer" className={`${btn} max-lg:hidden`}>Look closer</Button>
          </div>
          <Button type="button" variant="ghost" onClick={onLook} disabled={busy} data-testid="look-closer-phone" className={`${btn} lg:hidden`}>Look closer</Button>
        </div>
      )}
      {canUndo && (
        <div className="flex flex-wrap items-center justify-between gap-2" data-testid="undo-row">
          <p className="text-sm text-muted-foreground">
            {doneByChallenger(c) ? 'Done by Challenger' : 'Applied'}{c.effect?.due_at && ` · Undo until ${dayLabel(c.effect.due_at)}`}
          </p>
          <Button type="button" variant="outline" onClick={onUndo} disabled={undoing} data-testid="undo" className={btn}><Undo2Icon aria-hidden />{undoing ? 'Undoing…' : 'Undo'}</Button>
        </div>
      )}
    </div>
  )
}
