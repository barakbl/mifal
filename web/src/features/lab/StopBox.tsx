import { useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

const BTN = 'h-9 px-3 max-md:h-11 pointer-coarse:h-11'
export const NO_REASON = 'Write why you stop it.'

/**
 * The stop confirmation, inline in the Run step (R14, R91): what stays spent, that there is no verdict, a required reason, a solid red
 * "Stop the experiment" and a way back. An empty reason sends nothing, shows the error and focuses the field (R50, R95); Escape and
 * "Keep it running" close the box (R94). `spent` is the money already booked, '' when it is not known.
 */
export function StopBox({ id, spent, paused, pending, error, onStop, onClose }: {
  id: number
  spent: string
  paused: boolean
  pending: boolean
  error: string
  onStop: (reason: string) => void
  onClose: () => void
}) {
  const [reason, setReason] = useState('')
  const [empty, setEmpty] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const field = useRef<HTMLTextAreaElement>(null)

  // the heading takes the focus when the box opens
  useEffect(() => { heading.current?.focus() }, [])

  const submit = (ev: { preventDefault: () => void }) => {
    ev.preventDefault()
    if (pending) return
    if (!reason.trim()) {
      setEmpty(true)
      field.current?.focus()
      return
    }
    onStop(reason.trim())
  }

  return (
    <form
      data-testid="lab-stop-box"
      aria-labelledby="stop-title"
      noValidate
      onSubmit={submit}
      onKeyDown={(ev) => { if (ev.key === 'Escape' && !pending) { ev.stopPropagation(); onClose() } }}
      className="rounded-lg border p-4 sm:p-5"
    >
      <h4 id="stop-title" ref={heading} tabIndex={-1} className="text-base font-semibold outline-none">Stop experiment {id}?</h4>
      <p className="mt-3">{spent ? `The ${spent} already spent stays spent.` : 'What is already spent stays spent.'} There will be no verdict, and it cannot go on later.</p>
      <label htmlFor="stop-reason" className="mt-4 block text-sm font-semibold">Why do you stop it?</label>
      <p id="stop-reason-hint" className="mt-1 text-sm text-muted-foreground">Kept with the experiment, so you know it later.</p>
      <Textarea
        id="stop-reason"
        ref={field}
        name="reason"
        rows={3}
        value={reason}
        onChange={(ev) => { setReason(ev.target.value); if (empty) setEmpty(false) }}
        aria-invalid={empty || undefined}
        aria-describedby={cn('stop-reason-hint', empty && 'stop-reason-error')}
        disabled={pending}
        className="mt-2 min-h-20"
      />
      {empty ? <p id="stop-reason-error" role="alert" data-testid="lab-stop-reason-error" className="mt-1 text-sm text-destructive">{NO_REASON}</p> : null}
      {error ? <p role="alert" data-testid="lab-stop-error" className="mt-3 font-mono text-xs break-words text-destructive [overflow-wrap:anywhere]">{error}</p> : null}
      <div className="mt-4 flex flex-wrap gap-2 max-sm:flex-col max-sm:items-start">
        <Button type="submit" disabled={pending} className={cn(BTN, 'bg-destructive text-white hover:bg-destructive/90 focus-visible:ring-destructive/40 dark:text-background')}>Stop the experiment</Button>
        <Button type="button" variant="outline" onClick={onClose} disabled={pending} className={BTN}>{paused ? 'Keep it paused' : 'Keep it running'}</Button>
      </div>
    </form>
  )
}
