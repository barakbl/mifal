import { useState } from 'react'
import { CheckCircle2Icon, FlameIcon, LoaderCircleIcon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { useAutoFocus } from '@/hooks/use-mobile'
import { HttpError } from '@/lib/api/client/http'
import type { GrillAnswer, GrillDepth, GrillQuestion, GrillRound, Idea, IdeaGrillFinishRes } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { ACTION_BTN } from '../detail/touch'
import { AiSurface } from './AiSurface'
import { approx, DEFAULT_ESTIMATES, DEPTHS, grillEstimate, NO_COST_CAP, usd } from './format'
import { useEstimates, useGrillFinish, useGrillQuestions } from './hooks'

type Phase = 'pick' | 'asking' | 'working' | 'done' | 'failed'

interface Failure { message: string; retry: () => void; resumeAt: number | null; briefChanged: boolean }

/** 409 `brief_changed`: the brief moved on while the person answered; the same request fails the same way again. */
function isBriefChanged(e: unknown): boolean {
  return e instanceof HttpError && e.status === 409 && (e.body as { reason?: string } | null | undefined)?.reason === 'brief_changed'
}

/** Grill me on one idea: pick a depth, answer one question at a time, and the answers are written into the brief as a new
 *  version. Nothing starts before the person clicks Start, and the cost is shown before it and after every call. */
export function GrillPanel({ idea, onClose, onCompare }: { idea: Idea; onClose: () => void; onCompare: (from: number, to: number) => void }) {
  const autoFocusOk = useAutoFocus()
  const estimates = useEstimates().data ?? DEFAULT_ESTIMATES
  const questionsCall = useGrillQuestions(idea.id)
  const finishCall = useGrillFinish(idea.id)
  const [depth, setDepth] = useState<GrillDepth>('normal')
  const [phase, setPhase] = useState<Phase>('pick')
  const [base, setBase] = useState(0)
  const [rounds, setRounds] = useState<GrillRound[]>([])
  const [questions, setQuestions] = useState<GrillQuestion[]>([])
  const [qi, setQi] = useState(0)
  const [answers, setAnswers] = useState<GrillAnswer[]>([])
  const [roundDone, setRoundDone] = useState(false)
  const [cost, setCost] = useState(0)
  const [pick, setPick] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [failure, setFailure] = useState<Failure | null>(null)
  const [result, setResult] = useState<IdeaGrillFinishRes | null>(null)
  const [confirmClose, setConfirmClose] = useState(false)

  const asked = rounds.reduce((n, r) => n + r.questions.length, 0)
  const answered = rounds.reduce((n, r) => n + r.answers.length, 0) + answers.length
  const fail = (message: string, retry: () => void, resumeAt: number | null, briefChanged = false) => { setFailure({ message, retry, resumeAt, briefChanged }); setPhase('failed') }
  // answers that are not in the brief yet: closing now would lose them
  const unsaved = answered > 0 && phase !== 'done'
  const requestClose = () => { if (unsaved) setConfirmClose(true); else onClose() }

  const finish = (all: GrillAnswer[], open: string[], d: GrillDepth, version: number) => {
    if (all.length === 0) { onClose(); return }
    setPhase('working')
    finishCall.mutate({ depth: d, answers: all, open_questions: open, base_version: version }, {
      onSuccess: (r) => { setCost((c) => c + r.cost_usd); setResult(r); setPhase('done') },
      onError: (e) => fail(e.message, () => finish(all, open, d, version), null, isBriefChanged(e)),
    })
  }

  const fetchRound = (d: GrillDepth, done: GrillRound[], version: number) => {
    setPhase('working')
    questionsCall.mutate({ depth: d, rounds: done }, {
      onSuccess: (res) => {
        setCost((c) => c + res.cost_usd)
        if (res.questions.length === 0) { finish(done.flatMap((r) => r.answers), [], d, version); return }
        setQuestions(res.questions); setQi(0); setAnswers([]); setRoundDone(res.done); setPhase('asking')
      },
      onError: (e) => fail(e.message, () => fetchRound(d, done, version), done.length ? done.reduce((n, r) => n + r.questions.length, 0) + 1 : null, isBriefChanged(e)),
    })
  }

  const start = () => {
    setBase(idea.brief_versions); setRounds([]); setAnswers([]); setCost(0); setResult(null); setFailure(null)
    fetchRound(depth, [], idea.brief_versions)
  }
  const reset = () => { setPhase('pick'); setRounds([]); setQuestions([]); setAnswers([]); setCost(0); setFailure(null); setPick(null); setText('') }

  const q = questions[qi]
  const submit = (skip: boolean) => {
    if (!q) return
    let next = answers
    if (!skip) {
      const opt = q.options.find((o) => o.id === pick)
      const note = text.trim()
      const a: GrillAnswer = opt
        ? { question: q.text, answer: opt.label, source: 'option', notes: note, pick: opt.id === q.recommended?.option_id ? 'recommended' : opt.id === q.runner_up?.option_id ? 'runner_up' : 'other' }
        : { question: q.text, answer: note, source: 'custom', pick: 'custom' }
      next = [...answers, a]
    }
    setAnswers(next); setPick(null); setText('')
    if (qi + 1 < questions.length) { setQi(qi + 1); return }
    const done = [...rounds, { questions, answers: next }]
    setRounds(done)
    if (roundDone) finish(done.flatMap((r) => r.answers), [], depth, base)
    else fetchRound(depth, done, base)
  }
  const stop = () => {
    const all = [...rounds.flatMap((r) => r.answers), ...answers]
    finish(all, questions.slice(qi).map((x) => x.text), depth, base)
  }

  const canAnswer = pick !== null || text.trim().length > 0
  const total = asked + questions.length
  let footer: React.ReactNode = null
  if (phase === 'pick') {
    footer = (
      <div className="flex flex-col gap-2">
        <Button type="button" className={cn(ACTION_BTN, 'w-full')} onClick={start}><FlameIcon aria-hidden />Start {depth} grill · {approx(grillEstimate(estimates, depth))}</Button>
        <p className="text-xs text-muted-foreground">{NO_COST_CAP}</p>
      </div>
    )
  } else if (phase === 'asking') {
    footer = (
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="ghost" className={ACTION_BTN} onClick={stop}>Stop and keep answers</Button>
        <span className="ml-auto flex gap-2">
          <Button type="button" variant="outline" className={ACTION_BTN} onClick={() => submit(true)}>Skip</Button>
          <Button type="button" className={ACTION_BTN} disabled={!canAnswer} onClick={() => submit(false)}>Answer</Button>
        </span>
      </div>
    )
  } else if (phase === 'done' && result) {
    footer = (
      <div className="flex flex-wrap gap-2">
        {result.brief_version !== null && result.previous_version !== null && (
          <Button type="button" variant="outline" className={ACTION_BTN} onClick={() => { onCompare(result.previous_version!, result.brief_version!); onClose() }}>Compare v{result.previous_version} → v{result.brief_version}</Button>
        )}
        <Button type="button" variant="outline" className={ACTION_BTN} onClick={reset}>Grill again</Button>
        <Button type="button" className={cn(ACTION_BTN, 'ml-auto')} onClick={onClose}>Done</Button>
      </div>
    )
  } else if (phase === 'failed' && failure) {
    footer = (
      <div className="flex flex-wrap gap-2">
        {!failure.briefChanged && <Button type="button" className={ACTION_BTN} onClick={failure.retry}>{failure.resumeAt ? `Resume at question ${failure.resumeAt}` : 'Try again'}</Button>}
        <Button type="button" variant={failure.briefChanged ? 'default' : 'outline'} className={ACTION_BTN} onClick={reset}>Start over</Button>
      </div>
    )
  }

  if (confirmClose) {
    footer = (
      <div role="alertdialog" aria-label="Close Grill me?" data-testid="grill-close-confirm" className="flex flex-col gap-2">
        <p className="text-sm">You have {answered} {answered === 1 ? 'answer' : 'answers'} that {answered === 1 ? 'is' : 'are'} not in the brief yet. Closing now loses {answered === 1 ? 'it' : 'them'}.</p>
        <div className="flex flex-wrap gap-2">
          <Button type="button" autoFocus={autoFocusOk} className={ACTION_BTN} onClick={() => setConfirmClose(false)}>Keep going</Button>
          <Button type="button" variant="outline" className={ACTION_BTN} onClick={onClose}>Close and lose answers</Button>
        </div>
      </div>
    )
  }

  return (
    <AiSurface kind="dialog" testId="grill-panel" title="Grill me" description="Answer a few questions; the answers go into the brief." onClose={onClose} onRequestClose={requestClose} footer={footer}>
      {phase === 'pick' && (
        <div className="flex flex-col gap-4">
          <p className="text-sm">Pick how deep to go. You can stop at any question and keep what you answered.</p>
          <div role="radiogroup" aria-label="Depth" className="grid gap-2 md:grid-cols-3">
            {DEPTHS.map((d) => (
              <button
                key={d.id}
                type="button"
                role="radio"
                aria-checked={depth === d.id}
                data-testid={`depth-${d.id}`}
                onClick={() => setDepth(d.id)}
                className={cn('flex min-h-11 flex-col gap-1 rounded-xl border p-3 text-left outline-offset-2 hover:bg-muted', depth === d.id && 'border-foreground bg-muted')}
              >
                <span className="font-medium">{d.label}</span>
                <span className="text-xs text-muted-foreground">{d.blurb}</span>
                <span className="text-xs">about {estimates.questions[d.id] ?? '?'} questions · <strong className="font-medium">{approx(grillEstimate(estimates, d.id))}</strong></span>
              </button>
            ))}
          </div>
        </div>
      )}

      {phase === 'working' && (
        <div role="status" aria-live="polite" data-testid="grill-working" className="flex flex-col items-center gap-3 py-10 text-center">
          <LoaderCircleIcon className="size-6 animate-spin text-muted-foreground" aria-hidden />
          <p className="text-sm">{finishCall.isPending ? 'Writing your answers into the brief…' : 'Thinking of the next questions…'}</p>
          <p className="text-xs text-muted-foreground">{usd(cost)} so far</p>
        </div>
      )}

      {phase === 'asking' && q && (
        <div className="flex flex-col gap-4" data-testid="grill-question">
          <div className="flex items-center justify-between gap-2 text-sm">
            <span className="font-medium">Question {asked + qi + 1} of {total}{roundDone ? '' : '+'}</span>
            <span className="text-muted-foreground tabular-nums">{usd(cost)} so far</span>
          </div>
          <div role="progressbar" aria-label="Progress" aria-valuemin={0} aria-valuemax={total} aria-valuenow={asked + qi} className="h-1.5 overflow-hidden rounded-full bg-muted">
            <div className="h-full bg-foreground transition-all" style={{ width: `${(100 * (asked + qi)) / Math.max(total, 1)}%` }} />
          </div>
          {answered > 0 && (
            <details className="text-sm">
              <summary className="min-h-11 cursor-pointer py-2 text-muted-foreground">{answered} answered</summary>
              <ul className="space-y-1 pb-2">{[...rounds.flatMap((r) => r.answers), ...answers].map((a, i) => <li key={i} className="break-words"><span className="text-muted-foreground">{a.question}</span> → {a.answer}</li>)}</ul>
            </details>
          )}
          <fieldset className="flex flex-col gap-2">
            <legend className="font-medium break-words">{q.text}</legend>
            {q.why && <p className="text-xs break-words text-muted-foreground">{q.why}</p>}
            {q.options.map((o) => (
              <label key={o.id} className={cn('flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm', pick === o.id && 'border-foreground bg-muted')}>
                <input type="radio" name={`grill-${q.id}`} className="mt-0.5 size-4" checked={pick === o.id} onChange={() => setPick(o.id)} />
                <span className="min-w-0 flex-1 break-words">{o.label}</span>
                {q.recommended?.option_id === o.id && <span className="shrink-0 rounded-full bg-primary/10 px-1.5 text-[11px] font-medium text-primary">suggested</span>}
              </label>
            ))}
          </fieldset>
          <label className="flex flex-col gap-1 text-sm font-medium">
            Or in your own words
            <Textarea value={text} rows={3} onChange={(e) => setText(e.target.value)} className="text-base font-normal md:text-sm" />
          </label>
        </div>
      )}

      {phase === 'done' && result && (
        <div className="flex flex-col gap-3" data-testid="grill-done">
          <div role="status" className="flex items-start gap-2 rounded-xl border border-emerald-300 bg-emerald-50 p-3 text-sm dark:border-emerald-800/60 dark:bg-emerald-950/30">
            <CheckCircle2Icon className="mt-0.5 size-4 shrink-0 text-emerald-600" aria-hidden />
            <div>
              {result.brief_version !== null
                ? <p className="font-medium">Brief updated to v{result.brief_version}</p>
                : <p className="font-medium">The brief stays as it was: your answers changed nothing in it.</p>}
              <p className="text-muted-foreground">{answered} answers · {depth} · {usd(cost)}</p>
            </div>
          </div>
          {result.summary && <p className="text-sm">{result.summary}</p>}
          {result.changes.length > 0 && (
            <div>
              <h3 className="mb-1 text-sm font-medium">What changed</h3>
              <ul className="list-disc space-y-1 pl-5 text-sm">{result.changes.map((c) => <li key={c} className="break-words">{c}</li>)}</ul>
            </div>
          )}
        </div>
      )}

      {phase === 'failed' && failure && (
        <div role="alert" data-testid="grill-failed" className="flex items-start gap-2 rounded-xl border border-red-300 bg-red-50 p-3 text-sm dark:border-red-800/60 dark:bg-red-950/30">
          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-red-600" aria-hidden />
          <div className="min-w-0">
            <p className="font-medium">The grill stopped</p>
            <p className="break-words">{failure.briefChanged ? 'The brief changed while you were answering, so the same request would fail again. Start over to grill the new version.' : failure.message}</p>
            {answered > 0 && <p className="text-muted-foreground">Your {answered} answers are kept. {usd(cost)} so far.</p>}
          </div>
        </div>
      )}
    </AiSurface>
  )
}
