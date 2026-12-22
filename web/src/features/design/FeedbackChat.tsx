// A tester's review as a chat (#1095): what the feedback agent said, the warnings, and each change it proposed to approve, decline
// (with a one-line reason) or refine (a reply). A side panel on a desktop, a full-screen sheet on a phone. The text of the comments
// comes from anyone with the link: it is shown as text, never as markup.
import { useEffect, useRef, useState } from 'react'
import { CheckIcon, CircleAlertIcon, CrosshairIcon, MessageSquareIcon, SparklesIcon, TriangleAlertIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { useAutoFocus } from '@/hooks/use-mobile'
import type { Pin, ReviewComment, ReviewImport } from '@/lib/api/types'
import { STATUS_LABEL, validReason } from './pins'

const where = (c: { screen?: string; state?: string }) => [c.screen, c.state].filter(Boolean).join(' · ') || 'The demo'

function CommentRow({ c, unresolved, scope = '' }: { c: ReviewComment; unresolved: boolean; scope?: string }) {
  return (
    <li data-testid={`fb-comment-${scope}${c.id}`} className="space-y-0.5 break-words rounded-md bg-muted/40 p-2 text-xs">
      <p className="flex flex-wrap items-center gap-1.5 text-muted-foreground">
        <span>{where(c)}{c.label ? ` · ${c.label}` : ''}</span>
        {unresolved && (
          <span data-testid={`fb-unresolved-${scope}${c.id}`} className="inline-flex items-center gap-1 rounded-full bg-status-warn/10 px-2 py-0.5 font-medium text-status-warn-text">
            <TriangleAlertIcon className="size-3" aria-hidden /> Not found in this version
          </span>
        )}
      </p>
      <p className="whitespace-pre-wrap">{c.text}</p>
    </li>
  )
}

function Change({ pin, comments, unresolved, editable, busy, refining, onApprove, onDecline, onRefine, onShow }: {
  pin: Pin; comments: ReviewComment[]; unresolved: Set<string>; editable: boolean; busy: boolean; refining: boolean
  onApprove: () => void; onDecline: (reason: string) => void | Promise<void>; onRefine: (text: string) => void | Promise<void>; onShow: () => void
}) {
  const autoFocusOk = useAutoFocus()
  const [mode, setMode] = useState<'decline' | 'refine' | null>(null)
  const [reason, setReason] = useState('')
  const [reply, setReply] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const run = async (act: () => void | Promise<void>, verb: string, clear: () => void) => {
    setError(null)
    setSending(true)
    try { await act(); setMode(null); clear() } catch (e) { setError(`Could not ${verb}: ${e instanceof Error ? e.message : 'the request failed'}. Your text is kept; try again.`) } finally { setSending(false) }
  }
  const cancel = () => { setError(null); setMode(null) }
  const open = pin.status === 'proposed'
  const done = mode === null
  return (
    <li data-testid={`fb-change-${pin.id}`} className="space-y-2 rounded-lg border p-3 text-sm">
      <div className="flex items-center gap-2 text-xs">
        <span className="font-medium text-muted-foreground">{where(pin)}</span>
        <span data-testid={`fb-status-${pin.id}`} className="ml-auto rounded-full bg-muted px-2 py-0.5 font-medium">{STATUS_LABEL[pin.status]}</span>
      </div>
      <p data-testid={`fb-text-${pin.id}`} className="break-words">{pin.text}</p>
      {pin.status === 'rejected' && pin.reason && <p className="text-xs text-muted-foreground">Why: {pin.reason}</p>}
      {comments.length > 0 && (
        <details data-testid={`fb-comments-${pin.id}`} className="text-xs">
          <summary className="cursor-pointer text-muted-foreground max-md:flex max-md:min-h-11 max-md:items-center">
            {comments.length === 1 ? 'The comment behind it' : `The ${comments.length} comments behind it`}
            {comments.some((c) => unresolved.has(c.id)) ? ' · not all found' : ''}
          </summary>
          <ul className="mt-1 space-y-1.5">{comments.map((c) => <CommentRow key={c.id} c={c} unresolved={unresolved.has(c.id)} />)}</ul>
        </details>
      )}
      <Button variant="ghost" size="sm" className="-ml-2 max-md:h-11" data-testid={`fb-show-${pin.id}`} onClick={onShow}>
        <CrosshairIcon /> Show in the demo
      </Button>
      {open && editable && done && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`fb-approve-${pin.id}`} disabled={busy} onClick={onApprove}><CheckIcon /> Approve</Button>
          <Button variant="outline" size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`fb-decline-${pin.id}`} disabled={busy} onClick={() => setMode('decline')}><XIcon /> Decline</Button>
          <Button variant="outline" size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`fb-refine-${pin.id}`} disabled={busy} onClick={() => setMode('refine')}><SparklesIcon /> Refine</Button>
        </div>
      )}
      {open && mode === 'decline' && (
        <div className="space-y-2">
          <label htmlFor={`fb-why-${pin.id}`} className="text-xs font-medium">Why decline it? One line.</label>
          <Input
            id={`fb-why-${pin.id}`} data-testid={`fb-reason-${pin.id}`} autoFocus={autoFocusOk} value={reason} maxLength={200} className="max-md:h-11"
            onChange={(e) => { setReason(e.target.value); setError(null) }}
          />
          {error && <p role="alert" data-testid={`fb-error-${pin.id}`} className="text-xs text-status-fail-text">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" className="max-md:h-11" onClick={cancel}>Cancel</Button>
            <Button
              size="sm" className="max-md:h-11" data-testid={`fb-decline-confirm-${pin.id}`} disabled={!validReason(reason) || busy || sending}
              onClick={() => void run(() => onDecline(reason.trim()), 'decline it', () => setReason(''))}
            >Decline</Button>
          </div>
        </div>
      )}
      {open && mode === 'refine' && (
        <div className="space-y-2">
          <label htmlFor={`fb-reply-${pin.id}`} className="text-xs font-medium">What should it say instead?</label>
          <Textarea
            id={`fb-reply-${pin.id}`} data-testid={`fb-reply-${pin.id}`} autoFocus={autoFocusOk} rows={3} value={reply} maxLength={2000}
            onChange={(e) => { setReply(e.target.value); setError(null) }}
          />
          {error && <p role="alert" data-testid={`fb-error-${pin.id}`} className="text-xs text-status-fail-text">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" className="max-md:h-11" onClick={cancel}>Cancel</Button>
            <Button
              size="sm" className="max-md:h-11" data-testid={`fb-refine-send-${pin.id}`} disabled={!reply.trim() || busy || sending}
              onClick={() => void run(() => onRefine(reply.trim()), 'send it', () => setReply(''))}
            >Send</Button>
          </div>
        </div>
      )}
      {refining && <p data-testid={`fb-refining-${pin.id}`} className="text-xs text-muted-foreground" role="status">The agent is rewriting it…</p>}
    </li>
  )
}

export function FeedbackChat({ imp, pins, editable, busy, refiningId, onApprove, onDecline, onRefine, onShow, onClose }: {
  imp: ReviewImport
  /** the option's changes list: the chat shows the items of this import */
  pins: Pin[]
  editable: boolean
  busy: boolean
  refiningId: string | null
  onApprove: (pin: Pin) => void
  /** a promise that rejects keeps the form open with the typed text */
  onDecline: (pin: Pin, reason: string) => void | Promise<void>
  onRefine: (pin: Pin, text: string) => void | Promise<void>
  onShow: (pin: Pin) => void
  onClose: () => void
}) {
  const dialog = useRef<HTMLElement>(null)
  const closeBtn = useRef<HTMLButtonElement>(null)
  const closeRef = useRef(onClose)
  useEffect(() => { closeRef.current = onClose })
  // a modal: focus moves in, Tab stays inside, the page behind does not scroll, and focus goes back to the button that opened it
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    closeBtn.current?.focus()
    const onKey = (e: KeyboardEvent) => {
      const t = e.target
      // Escape in a text box would throw the typed reason away
      if (e.key === 'Escape') { if (!(t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement)) closeRef.current(); return }
      if (e.key !== 'Tab' || !dialog.current) return
      const items = Array.from(dialog.current.querySelectorAll<HTMLElement>('button, input, textarea, summary, [href], [tabindex]:not([tabindex="-1"])')).filter((el) => !el.hasAttribute('disabled'))
      if (items.length === 0) return
      const first = items[0]
      const last = items[items.length - 1]
      const at = document.activeElement
      if (!dialog.current.contains(at)) { e.preventDefault(); first.focus() }
      else if (e.shiftKey && at === first) { e.preventDefault(); last.focus() }
      else if (!e.shiftKey && at === last) { e.preventDefault(); first.focus() }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
      if (opener?.isConnected) opener.focus()
    }
  }, [])
  const unresolved = new Set(imp.unresolved)
  const items = imp.changes.map((id) => pins.find((p) => p.id === id)).filter((p): p is Pin => p !== undefined)
  const byId = new Map(imp.comments.map((c) => [c.id, c]))
  const unresolvedComments = imp.comments.filter((c) => unresolved.has(c.id))
  return (
    <div className="fixed inset-0 z-50 flex md:justify-end" data-testid="feedback-chat-root">
      <div className="hidden flex-1 bg-black/30 md:block" aria-hidden data-testid="feedback-scrim" onClick={onClose} />
      <section
        ref={dialog} role="dialog" aria-modal="true" aria-label="Tester review" data-testid="feedback-chat"
        className="flex h-full w-full flex-col bg-background md:w-[28rem] md:border-l md:shadow-lg"
      >
        <header className="flex shrink-0 items-center gap-2 border-b px-3 py-2">
          <MessageSquareIcon className="size-4 text-muted-foreground" aria-hidden />
          <h2 className="min-w-0 flex-1 truncate text-sm font-semibold">
            Tester review of {imp.reviewed}{imp.rating ? ` · ${imp.rating}/5` : ''}
          </h2>
          <Button ref={closeBtn} variant="ghost" size="icon" className="size-11 md:size-8" aria-label="Close the review" data-testid="feedback-close" onClick={onClose}><XIcon /></Button>
        </header>
        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
          {imp.warnings.map((w) => (
            <p key={w} role="alert" data-testid="feedback-warning" className="flex items-start gap-2 rounded-lg border border-status-warn/40 bg-status-warn/10 p-2.5 text-sm text-status-warn-text">
              <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> <span>{w}</span>
            </p>
          ))}
          {imp.paused && (
            <p role="alert" data-testid="feedback-paused" className="flex items-start gap-2 rounded-lg border border-status-fail-text/30 p-2.5 text-sm text-status-fail-text">
              <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> <span>The run budget is used up, so the agent did not read this review. Raise the budget and load the file again.</span>
            </p>
          )}
          {imp.message && <p data-testid="feedback-message" className="whitespace-pre-wrap break-words rounded-lg bg-muted/50 p-3 text-sm">{imp.message}</p>}
          {imp.summary && (
            <details className="text-xs" data-testid="feedback-summary">
              <summary className="cursor-pointer text-muted-foreground max-md:flex max-md:min-h-11 max-md:items-center">What the tester wrote about the demo</summary>
              <p className="mt-1 whitespace-pre-wrap break-words">{imp.summary}</p>
            </details>
          )}
          {unresolvedComments.length > 0 && (
            <details className="text-xs" data-testid="feedback-unresolved">
              <summary className="cursor-pointer font-medium text-status-warn-text max-md:flex max-md:min-h-11 max-md:items-center">
                {unresolvedComments.length} {unresolvedComments.length === 1 ? 'comment points' : 'comments point'} at something that is not in {imp.version}
              </summary>
              <ul className="mt-1 space-y-1.5">{unresolvedComments.map((c) => <CommentRow key={c.id} c={c} unresolved scope="top-" />)}</ul>
            </details>
          )}
          {items.length > 0 ? (
            <ul className="space-y-2.5" aria-label="Proposed changes">
              {items.map((p) => (
                <Change
                  key={p.id} pin={p} editable={editable} busy={busy} refining={refiningId === p.id} unresolved={unresolved}
                  comments={(p.notes ?? []).map((id) => byId.get(id)).filter((c): c is ReviewComment => c !== undefined)}
                  onApprove={() => onApprove(p)} onDecline={(r) => onDecline(p, r)} onRefine={(t) => onRefine(p, t)} onShow={() => onShow(p)}
                />
              ))}
            </ul>
          ) : !imp.paused && <p data-testid="feedback-none" className="text-sm text-muted-foreground">No change was proposed.</p>}
        </div>
      </section>
    </div>
  )
}
