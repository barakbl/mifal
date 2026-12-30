// "Assumptions to check" (#1414): the rules of the product the designer assumed instead of reading them (a limit, an allowed
// step, a reason, the name of a state). Each one is answered here: Right, or a correction, which becomes an approved change
// that the next Apply sends. One nobody answers goes into the build tickets as "Not checked", never as a rule.
import { useState } from 'react'
import { CheckCircle2Icon, PencilLineIcon, TriangleAlertIcon, Undo2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { useAutoFocus } from '@/hooks/use-mobile'
import type { Assumption, AssumptionAnswer } from '@/lib/api/types'

const MAX_CORRECTION = 1000

/** Resolves when the answer is saved, rejects when it is not (the card keeps what was typed then). */
type AnswerFn = (id: string, body: AssumptionAnswer) => Promise<unknown>

function Row({ a, editable, busy, onAnswer }: {
  a: Assumption; editable: boolean; busy: boolean; onAnswer: AnswerFn
}) {
  const autoFocusOk = useAutoFocus()
  const [correcting, setCorrecting] = useState(false)
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  // Right and Take back: the hook already shows a toast when the save fails
  const send = (body: AssumptionAnswer) => { void onAnswer(a.id, body).catch(() => undefined) }
  const submit = () => {
    const correction = text.trim()
    if (!correction) return
    setError('')
    onAnswer(a.id, { answer: 'correct', correction }).then(
      () => setCorrecting(false),
      (e: unknown) => setError(e instanceof Error && e.message ? e.message : 'The correction was not saved.'),
    )
  }
  return (
    <li data-testid="assumption" data-status={a.status} className="space-y-2 rounded-lg border bg-background p-3 text-sm">
      <p data-testid="assumption-text" className="break-words font-medium [overflow-wrap:anywhere]">{a.text}</p>
      {(a.screen || a.settles) && (
        <p className="break-words text-xs text-muted-foreground [overflow-wrap:anywhere]">
          {a.screen && <span data-testid="assumption-screen">On {a.screen}. </span>}
          {a.settles && <span data-testid="assumption-settles">Would settle it: {a.settles}</span>}
        </p>
      )}
      {a.status === 'right' && (
        <div className="flex flex-wrap items-center gap-2">
          <span data-testid="assumption-confirmed" className="inline-flex items-center gap-1.5 text-xs font-medium text-status-ok-text">
            <CheckCircle2Icon className="size-4" aria-hidden /> Confirmed. The designer keeps it.
          </span>
          {editable && (
            <Button variant="ghost" size="sm" className="max-md:h-11" data-testid="assumption-reopen" disabled={busy} onClick={() => send({ answer: 'reopen' })}>
              <Undo2Icon /> Take back
            </Button>
          )}
        </div>
      )}
      {a.status === 'corrected' && (
        <p data-testid="assumption-corrected" className="break-words text-xs [overflow-wrap:anywhere]">
          <span className="font-medium">Corrected:</span> {a.correction}
          <span className="text-muted-foreground"> · on the changes list{a.pin ? ` (${a.pin})` : ''}: the next Apply sends it.</span>
        </p>
      )}
      {a.status === 'open' && !correcting && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" className="max-md:h-11 max-md:flex-1" data-testid="assumption-right" disabled={!editable || busy} onClick={() => send({ answer: 'right' })}>
            <CheckCircle2Icon /> Right
          </Button>
          <Button size="sm" variant="outline" className="max-md:h-11 max-md:flex-1" data-testid="assumption-correct" disabled={!editable || busy} onClick={() => { setCorrecting(true); setText(''); setError('') }}>
            <PencilLineIcon /> Correct it
          </Button>
        </div>
      )}
      {a.status === 'open' && correcting && (
        <form
          className="space-y-2"
          onSubmit={(e) => { e.preventDefault(); submit() }}
        >
          <Textarea
            value={text} maxLength={MAX_CORRECTION} rows={3} autoFocus={autoFocusOk} data-testid="assumption-correction"
            aria-label={`What is right instead of: ${a.text}`} placeholder="What is right instead"
            className="min-h-20 text-base md:text-sm" onChange={(e) => setText(e.target.value)}
          />
          {error && (
            <p role="alert" data-testid="assumption-error" className="break-words text-xs font-medium text-status-fail-text [overflow-wrap:anywhere]">
              Not saved: {error}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" size="sm" className="max-md:h-11 max-md:flex-1" data-testid="assumption-correct-save" disabled={busy || !text.trim()}>Save as a change</Button>
            <Button type="button" size="sm" variant="ghost" className="max-md:h-11" onClick={() => { setCorrecting(false); setError('') }}>Cancel</Button>
          </div>
        </form>
      )}
    </li>
  )
}

export function AssumptionsCard({ items, editable, busy, onAnswer }: {
  items: Assumption[]; editable: boolean; busy: boolean; onAnswer: AnswerFn
}) {
  if (items.length === 0) return null
  const open = items.filter((a) => a.status === 'open').length
  return (
    <section aria-label="Assumptions to check" id="assumptions" data-testid="assumptions" className="min-w-0 scroll-mt-24 space-y-3 rounded-xl border bg-card p-3.5">
      <div className="space-y-1">
        <h3 className="flex flex-wrap items-center gap-2 text-sm font-semibold">
          <TriangleAlertIcon className="size-4 shrink-0 text-status-warn-text" aria-hidden />
          Assumptions to check
          <span data-testid="assumptions-open" className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">
            {open === 0 ? 'all answered' : `${open} open`}
          </span>
        </h3>
        <p className="text-xs text-muted-foreground">
          The designer guessed these rules of the product. Say Right, or what is right instead. A guess nobody answers goes into the tickets as “Not checked”, never as a rule.
        </p>
      </div>
      {!editable && <p data-testid="assumptions-locked" className="text-xs text-muted-foreground">Only the latest version of an open design can be changed.</p>}
      <ul className="space-y-2">
        {items.map((a) => <Row key={a.id} a={a} editable={editable} busy={busy} onAnswer={onAnswer} />)}
      </ul>
    </section>
  )
}
