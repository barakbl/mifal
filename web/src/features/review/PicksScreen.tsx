import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { api, HttpError } from '@/lib/api/client'
import type { PickQuestion, PickRound } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useInvalidateReview, type ReviewResult } from './hooks'

type Who = 'keep' | 'mifal' | 'assistant'

const labelOf = (q: PickQuestion, optionId: string | null | undefined) => q.options.find((o) => o.id === optionId)?.label ?? optionId ?? ''
const lockedAt = (iso: string | null | undefined) => {
  const d = iso ? new Date(iso) : null
  return d && !Number.isNaN(d.getTime()) ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : ''
}

/** What the owner chose for a question when a voice is picked: that voice's option, or their own first pick. */
function finalFor(q: PickQuestion, who: Who) {
  const voice = who === 'mifal' ? q.mifal : who === 'assistant' && !q.assistant?.late ? q.assistant : null
  return voice?.option && voice.option !== q.first?.option ? { question: q.id, option: voice.option } : { question: q.id, option: q.first?.option ?? null, text: q.first?.text ?? null }
}

/**
 * The second screen of "answer first" (#1473): after the last first pick, before anything is sent. For each question where a
 * voice differs: the owner's pick with "You get", then mifal's one try to convince (the Planner's own words, stored with the
 * question) and the assistant's, and equal buttons: Keep mine, Switch (one per other pick). No warning colour, no confirm step.
 */
export function PicksScreen({ number, ticket, seq, onDone }: { number: number; ticket: string; seq: number; onDone?: (r: ReviewResult) => void }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const invalidate = useInvalidateReview(number, ticket, seq)
  const key = ['repo', repo, 'picks', number] as const
  const round = useQuery({ queryKey: key, queryFn: () => api.getPicks(repo, number) })
  const [choice, setChoice] = useState<Record<string, Who>>({})
  const [busy, setBusy] = useState(false)
  const [marked, setMarked] = useState<Record<string, boolean>>({})

  if (round.isError) return <p className="p-4 text-sm" role="alert">Couldn’t load the picks.</p>
  if (!round.data) return <div className="h-32 animate-pulse rounded-lg bg-muted/50" aria-busy="true" aria-label="Loading picks" />
  const data: PickRound = round.data
  const differing = data.questions.filter((q) => q.differs)
  const same = data.questions.filter((q) => !q.differs && q.mifal)

  const send = async (picks: ReturnType<typeof finalFor>[]) => {
    setBusy(true)
    try {
      await api.postPicks(repo, number, 'final', { round: data.round, picks })
      toast.success(`Answer sent. #${number} is resuming.`)
      invalidate()
      void qc.invalidateQueries({ queryKey: key })
      onDone?.('sent')
    } catch (e) {
      if (e instanceof HttpError && e.status === 409) { toast.info('Already answered', { description: e.message }); invalidate(); onDone?.('stale') } else toast.error('Could not send your answer', { description: e instanceof Error ? e.message : undefined })
    } finally { setBusy(false) }
  }
  const pick = (q: PickQuestion, who: Who) => {
    if (differing.length === 1) void send(data.questions.map((x) => (x.id === q.id ? finalFor(x, who) : finalFor(x, 'keep'))))
    else setChoice((c) => ({ ...c, [q.id]: who }))
  }
  const notInQuestion = async (q: PickQuestion) => {
    try { await api.postPicks(repo, number, 'not-in-question', { round: data.round, question: q.id }); setMarked((m) => ({ ...m, [q.id]: true })) } catch (e) { toast.error('Could not mark it', { description: e instanceof Error ? e.message : undefined }) }
  }
  // with several questions nothing is sent until "Send answers": the chosen button shows it (Keep mine by default)
  const on = (q: PickQuestion, who: Who) => differing.length > 1 && (choice[q.id] ?? 'keep') === who
  const btn = 'min-h-11 w-full flex-1 justify-center whitespace-normal text-center'
  return (
    <div className="space-y-5 p-4 sm:p-5" data-testid="picks-screen">
      <h3 className="text-sm font-semibold">mifal’s picks</h3>
      {same.map((q) => <p key={q.id} className="text-sm text-muted-foreground" data-testid={`picks-same-${q.id}`}>mifal picked the same ({labelOf(q, q.first?.option)}).</p>)}
      {differing.map((q) => {
        const agree = q.mifal && q.assistant && !q.assistant.late && q.mifal.option === q.assistant.option
        const targets: { who: Who; label: string }[] = []
        if (q.mifal && q.mifal.option !== q.first?.option) targets.push({ who: 'mifal', label: 'mifal' })
        if (q.assistant && !q.assistant.late && q.assistant.option !== q.first?.option && !(agree && targets.length)) targets.push({ who: 'assistant', label: 'your assistant' })
        const many = targets.length > 1
        return (
          <section key={q.id} className="space-y-3 rounded-lg border p-3" data-testid={`picks-${q.id}`} aria-label={q.question}>
            <p className="text-sm font-medium">{q.question}</p>
            <div className="rounded-md bg-muted/50 px-3 py-2 text-sm" data-testid={`picks-yours-${q.id}`}>
              <p><span className="font-medium">You picked:</span> {q.first?.option ? labelOf(q, q.first.option) : `${q.first?.text} (own words)`}{q.not_sure ? ' (after “not sure”)' : ''}</p>
              {q.owner_you_get && <p className="text-muted-foreground"><span className="font-medium text-foreground">You get:</span> {q.owner_you_get}</p>}
            </div>
            {q.mifal && q.mifal.option !== q.first?.option && (
              <div className="rounded-md px-3 py-2 text-sm ring-1 ring-border ring-inset" data-testid={`picks-mifal-${q.id}`}>
                <p><span className="font-medium">mifal picked:</span> {labelOf(q, q.mifal.option)}</p>
                {q.mifal.why && <p className="text-muted-foreground"><span className="font-medium text-foreground">Why:</span> {q.mifal.why}</p>}
                {q.mifal.catch && <p className="text-muted-foreground"><span className="font-medium text-foreground">The catch of your pick:</span> {q.mifal.catch}</p>}
              </div>
            )}
            {q.assistant && (
              <div className="rounded-md px-3 py-2 text-sm ring-1 ring-border ring-inset" data-testid={`picks-assistant-${q.id}`}>
                <p><span className="font-medium">Your assistant picked:</span> {labelOf(q, q.assistant.option)} <span className="text-xs text-muted-foreground">({q.assistant.late ? 'late, not counted' : `locked at ${lockedAt(q.assistant.locked_at)}, before your answer`})</span></p>
                {!q.assistant.late && q.assistant.option !== q.first?.option && q.assistant.why && <p className="text-muted-foreground"><span className="font-medium text-foreground">Why:</span> {q.assistant.why}</p>}
                {!q.assistant.late && q.assistant.option !== q.first?.option && q.assistant.catch && <p className="text-muted-foreground"><span className="font-medium text-foreground">The catch of your pick:</span> {q.assistant.catch}</p>}
              </div>
            )}
            {agree && <p className="text-xs text-muted-foreground" data-testid={`picks-same-model-${q.id}`}>mifal and your assistant agree, but both may be the same kind of model, so this is not proof.</p>}
            <div className="flex flex-col gap-2 sm:flex-row" role="group" aria-label="Your final answer">
              <Button type="button" variant="outline" className={cn(btn, on(q, 'keep') && 'bg-accent ring-2 ring-foreground')} disabled={busy} aria-pressed={differing.length > 1 ? on(q, 'keep') : undefined} data-testid={`keep-${q.id}`} onClick={() => pick(q, 'keep')}>Keep mine</Button>
              {targets.map((t) => (
                <Button key={t.who} type="button" variant="outline" className={cn(btn, on(q, t.who) && 'bg-accent ring-2 ring-foreground')} disabled={busy} aria-pressed={differing.length > 1 ? on(q, t.who) : undefined} data-testid={`switch-${t.who}-${q.id}`} onClick={() => pick(q, t.who)}>
                  {many ? `Switch to ${t.label}` : 'Switch'}
                </Button>
              ))}
            </div>
            <button type="button" className="min-h-9 text-xs text-muted-foreground underline-offset-2 hover:underline disabled:no-underline" disabled={!!marked[q.id]} onClick={() => void notInQuestion(q)} data-testid={`not-in-question-${q.id}`}>
              {marked[q.id] ? 'Marked: this round is not counted' : 'This wasn’t in the question'}
            </button>
          </section>
        )
      })}
      {differing.length > 1 && (
        <Button type="button" className="min-h-11 w-full sm:w-auto" disabled={busy} data-testid="picks-send" onClick={() => void send(data.questions.map((q) => finalFor(q, choice[q.id] ?? 'keep')))}>
          Send answers
        </Button>
      )}
    </div>
  )
}
