import { useState } from 'react'
import { CheckIcon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { Regression, RegressionEvent } from '@/lib/api/types'
import { dayLabel } from '@/features/challenger/lib'
import { formatRelative } from '@/lib/format-run'
import { useAnswerRegression, useRegression, type RegressionAnswerKind } from './hooks'

const FIELD = 'h-9 min-w-0 rounded-lg border border-input bg-background px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11'
const BTN = 'max-md:h-11 max-md:flex-1'

/** The answer given, from the newest event that is not the guess itself. */
function answer(reg: Regression): { text: string; event: RegressionEvent | null } | null {
  if (reg.caused_by === null) return null
  const event = [...reg.events].reverse().find((e) => e.kind !== 'guessed') ?? null
  if (reg.caused_by === 0) return { text: 'Not a regression', event }
  return { text: event?.kind === 'changed' ? `Changed to #${reg.caused_by}` : `Confirmed #${reg.caused_by}`, event }
}

/** #1215: the guessed ticket behind a bug found after merge, with Confirm, Change and Not a regression. */
export function RegressionGuess({ repo, number, now }: { repo: string; number: number; now: number }) {
  const q = useRegression(repo, number, true)
  const send = useAnswerRegression(repo, number)
  const [picking, setPicking] = useState(false)
  const [other, setOther] = useState('')
  const reg = q.data

  if (q.isPending) return <p className="text-xs text-muted-foreground" data-testid="regression-loading" aria-busy="true">Looking for the ticket behind this bug…</p>
  if (!reg) return <p role="alert" data-testid="regression-error" className="text-xs text-status-fail-text">error: could not load the guess. next: reload the page ({(q.error as Error).message})</p>

  const done = answer(reg)
  const submit = (a: RegressionAnswerKind) => send.mutate(a, { onSuccess: () => { setPicking(false); setOther('') } })
  const otherN = Number(other)
  const otherOk = Number.isInteger(otherN) && otherN > 0

  return (
    <div className="space-y-2 rounded-lg bg-muted/40 px-3 py-2 text-sm" data-testid="regression-guess" data-answer={done ? (reg.caused_by === 0 ? 'none' : done.text.startsWith('Changed') ? 'changed' : 'confirmed') : 'open'}>
      {done ? (
        <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5" data-testid="regression-result">
          <CheckIcon className="size-4 shrink-0 text-status-ok-text" aria-hidden />
          <strong>{done.text}</strong>
          {done.event && <span className="text-xs text-muted-foreground">{done.event.who === 'auto' || reg.source === 'auto' ? 'automatically' : `by ${done.event.who}`} · {formatRelative(done.event.at, now)}</span>}
        </p>
      ) : (
        <>
          {reg.guess ? (
            <p data-testid="regression-why">
              <span className="text-muted-foreground">Agent's guess: </span><strong>#{reg.guess.ticket}</strong>{reg.guess.why && <span className="break-words"> · {reg.guess.why}</span>}
              {(() => { const cand = reg.candidates.find((c) => c.ticket === reg.guess?.ticket); return cand?.pr != null && <span className="text-muted-foreground" data-testid="regression-pr"> · PR #{cand.pr}{cand.merged_at && `, merged ${dayLabel(cand.merged_at)}`}</span> })()}
            </p>
          ) : reg.blocked ? (
            <p data-testid="regression-blocked" className="flex items-start gap-1.5 break-words text-status-warn-text"><TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /><span>{reg.blocked}</span></p>
          ) : (
            <p className="text-muted-foreground" data-testid="regression-none">No guess yet. {reg.candidates.length ? 'Pick the ticket yourself.' : 'No merged ticket touches the same files.'}</p>
          )}
          <div className="flex flex-wrap gap-2 max-md:flex-col md:flex-row" data-testid="regression-actions">
            <div className="flex gap-2 max-md:w-full">
              {reg.guess && <Button size="sm" className={BTN} disabled={send.isPending} onClick={() => submit({ kind: 'confirm' })}>Confirm #{reg.guess.ticket}</Button>}
              <Button size="sm" variant="outline" className={BTN} aria-expanded={picking} disabled={send.isPending} onClick={() => setPicking((p) => !p)}>Change…</Button>
              <Button size="sm" variant="outline" className={BTN} disabled={send.isPending} onClick={() => submit({ kind: 'none' })}>Not a regression</Button>
            </div>
          </div>
          {picking && (
            <form
              className="flex flex-col gap-2 sm:flex-row sm:items-center" data-testid="regression-picker"
              onSubmit={(e) => { e.preventDefault(); if (otherOk) submit({ kind: 'change', ticket: otherN }) }}
            >
              {reg.candidates.length > 0 && (
                <ul className="flex flex-wrap gap-1.5" aria-label="Candidates">
                  {reg.candidates.map((c) => (
                    <li key={c.ticket}>
                      <Button type="button" size="sm" variant="outline" className="max-md:h-11" disabled={send.isPending} aria-label={`Use #${c.ticket}: ${c.reason || 'merged ticket'}`} onClick={() => submit({ kind: 'change', ticket: c.ticket })}>#{c.ticket}</Button>
                    </li>
                  ))}
                </ul>
              )}
              <label className="flex items-center gap-2 text-xs text-muted-foreground">
                Another closed ticket
                <input type="number" min={1} inputMode="numeric" value={other} onChange={(e) => setOther(e.target.value)} aria-label="Ticket number" className={`${FIELD} w-28`} />
              </label>
              <Button type="submit" size="sm" className="max-md:h-11" disabled={!otherOk || send.isPending}>Use this ticket</Button>
            </form>
          )}
          {picking && reg.candidates.length > 0 && (
            <ul className="space-y-0.5 text-xs text-muted-foreground" data-testid="regression-candidates">
              {reg.candidates.map((c) => <li key={c.ticket} className="break-words">#{c.ticket}{c.reason && ` · ${c.reason}`}</li>)}
            </ul>
          )}
        </>
      )}
      {send.isError && <p role="alert" data-testid="regression-send-error" className="break-words text-xs text-status-fail-text">{(send.error as Error).message}</p>}
    </div>
  )
}
