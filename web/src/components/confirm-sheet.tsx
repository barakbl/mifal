// One look and behaviour for confirmations of hard-to-undo actions (the ReplaceDialog / AlertDialog style): a centred
// alertdialog on desktop, a bottom sheet on a phone so the keyboard does not cover it. Focus moves in when it opens.
import { Loader2Icon } from 'lucide-react'
import { useRef, useState } from 'react'
import { AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

/** "yes", in any case: the same rule the server applies (it trims too) */
export const isYes = (text: string) => text.trim().toLowerCase() === 'yes'

const SHEET =
  'data-[size=default]:sm:max-w-md max-md:top-auto max-md:bottom-[var(--kb-inset,0px)] max-md:left-0 max-md:max-w-none max-md:translate-x-0 max-md:translate-y-0 ' +
  'max-md:rounded-b-none max-md:max-h-[calc(var(--vvh,100dvh)*0.85)] max-md:overflow-y-auto max-md:pb-[max(1rem,env(safe-area-inset-bottom))] data-[size=default]:max-md:max-w-none'

export interface ConfirmSheetProps {
  open: boolean
  title: string
  description?: React.ReactNode
  confirmLabel: string
  /** shown instead of the label while `pending` */
  pendingLabel?: string
  cancelLabel?: string
  tone?: 'default' | 'destructive'
  pending?: boolean
  confirmDisabled?: boolean
  testId?: string
  confirmTestId?: string
  cancelTestId?: string
  onConfirm: () => void
  onCancel: () => void
  /** extra content between the text and the buttons (an input, a warning) */
  children?: React.ReactNode
  /** what to focus on open; the confirm button by default */
  initialFocus?: React.RefObject<HTMLElement | null>
}

export function ConfirmSheet({
  open, title, description, confirmLabel, pendingLabel, cancelLabel = 'Cancel', tone = 'default', pending = false, confirmDisabled = false,
  testId, confirmTestId, cancelTestId, onConfirm, onCancel, children, initialFocus,
}: ConfirmSheetProps) {
  const confirmRef = useRef<HTMLButtonElement>(null)
  const btn = 'max-md:h-auto max-md:min-h-11 max-md:w-full max-md:whitespace-normal max-md:py-2'
  return (
    <AlertDialog open={open} onOpenChange={(o) => !o && !pending && onCancel()}>
      <AlertDialogContent data-testid={testId} initialFocus={initialFocus ?? confirmRef} className={SHEET}>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          {description ? <AlertDialogDescription>{description}</AlertDialogDescription> : null}
        </AlertDialogHeader>
        {children}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="outline" className={btn} data-testid={cancelTestId} disabled={pending} onClick={onCancel}>{cancelLabel}</Button>
          <Button
            ref={confirmRef} type="button" variant={tone === 'destructive' ? 'destructive' : 'default'} className={btn}
            data-testid={confirmTestId} disabled={confirmDisabled || pending} onClick={onConfirm}
          >
            {pending ? <Loader2Icon className="animate-spin" aria-hidden /> : null}
            {pending && pendingLabel ? pendingLabel : confirmLabel}
          </Button>
        </div>
      </AlertDialogContent>
    </AlertDialog>
  )
}

/** A confirmation that goes on only after "yes" is typed. The input has focus when it opens. */
export function TypedYesConfirm({
  inputTestId, inputLabel = 'Type yes to confirm', onConfirm, confirmDisabled = false, pending = false, error, ...rest
}: Omit<ConfirmSheetProps, 'initialFocus' | 'onConfirm' | 'children'> & {
  inputTestId?: string
  inputLabel?: string
  error?: string | null
  onConfirm: (typed: string) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [typed, setTyped] = useState('')
  const ok = isYes(typed) && !pending && !confirmDisabled
  return (
    <ConfirmSheet
      {...rest}
      pending={pending}
      confirmDisabled={!isYes(typed) || confirmDisabled}
      initialFocus={inputRef}
      onConfirm={() => { if (ok) onConfirm(typed) }}
    >
      <Input
        ref={inputRef}
        data-testid={inputTestId}
        aria-label={inputLabel}
        autoComplete="off"
        autoCapitalize="none"
        spellCheck={false}
        placeholder="yes"
        value={typed}
        disabled={pending}
        onChange={(e) => setTyped(e.target.value)}
        onFocus={(e) => e.currentTarget.scrollIntoView?.({ block: 'nearest' })}
        onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); if (ok) onConfirm(typed) } }}
        className="h-9 max-md:h-11"
      />
      {error ? <p role="alert" className="text-sm text-status-fail-text">{error}</p> : null}
    </ConfirmSheet>
  )
}
