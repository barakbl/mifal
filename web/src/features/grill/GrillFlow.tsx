import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { CheckIcon, FlameIcon, LoaderCircleIcon, RotateCcwIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useGrillFinish, useGrillQuestions, useGrillResearch } from '@/hooks/use-runtime'
import type { GrillAnswer, GrillContext, GrillFinishResponse, GrillLevel, GrillQuestion, GrillResearchResponse } from '@/lib/api/types'
import { CUSTOM, EMPTY, allAnswers, roundTitle, wireRounds, type Pick, type RoundState } from './grill-model'
import { GrillRound } from './GrillRound'
import { GrillAnswers } from './GrillSummary'

const GRILL_LEVELS: { id: GrillLevel; label: string; hint: string }[] = [
  { id: 'shallow', label: 'Shallow', hint: 'One round: the decisions everything else depends on.' },
  { id: 'in_depth', label: 'In depth', hint: 'Round after round until nothing is left open. It reads the repo to settle facts itself.' },
]
const DEFAULT_GRILL_LEVEL: GrillLevel = 'in_depth'
const DEFAULT_MAX_ROUNDS = 6
const METHOD_URL = 'https://github.com/mattpocock/skills/tree/main/skills/productivity/grilling'

type Phase = 'level' | 'loading' | 'asking' | 'finishing' | 'summary' | 'applied'

/**
 * "Grill me": the planner interviews the person (depth, then rounds of questions with a recommended and a runner-up
 * answer, answered from the keyboard, and an optional costly "Deep research"), then shows a summary and a proposal.
 * Nothing is applied until `onApply` is triggered by the person's approval. State lives here; closing resets everything.
 */
export function GrillFlow({
  getContext, text, preview, canApply, stale = false, applyLabel, onApply, onClose,
}: {
  /** the context to send, read when the person starts (so it is the draft or graph at that moment) */
  getContext: () => GrillContext
  /** what the person typed in the chat input */
  text: string
  /** a preview of the proposal in the summary */
  preview: (res: GrillFinishResponse) => ReactNode
  /** whether the response carries a proposal for this chat */
  canApply: (res: GrillFinishResponse) => boolean
  /** the target changed since the questions were generated */
  stale?: boolean
  applyLabel: string
  onApply: (res: GrillFinishResponse) => void
  onClose: () => void
}) {
  const questionsM = useGrillQuestions()
  const researchM = useGrillResearch()
  const finishM = useGrillFinish()
  const [level, setLevel] = useState<GrillLevel>(DEFAULT_GRILL_LEVEL)
  const [phase, setPhase] = useState<Phase>('level')
  const [rounds, setRounds] = useState<RoundState[]>([]) // the last one is the current round
  const [result, setResult] = useState<GrillFinishResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [researchError, setResearchError] = useState<string | null>(null)
  const [researching, setResearching] = useState<string | null>(null) // question id
  const ctx = useRef<GrillContext | null>(null)
  const alive = useRef(true)
  const run = useRef(0) // bumped by every start / cancel, so an answer to an older request is dropped
  const retry = useRef<(() => void) | null>(null)
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  useEffect(() => {
    if (phase === 'asking') return // the round puts the focus on its first option itself
    root.current?.scrollIntoView?.({ block: 'nearest' })
    root.current?.focus({ preventScroll: true }) // keep keyboard and screen-reader users in the flow
  }, [phase])

  const fail = (e: unknown) => setError(e instanceof Error ? e.message : 'Unknown error')
  const current = rounds[rounds.length - 1] as RoundState | undefined

  const start = async () => {
    const mine = ++run.current
    retry.current = () => void start()
    setError(null)
    setPhase('loading')
    try {
      ctx.current = getContext()
      const res = await questionsM.mutateAsync({ context: ctx.current, level, text, rounds: [] })
      if (!alive.current || run.current !== mine) return
      setRounds([{ n: res.round ?? 1, questions: res.questions, picks: {}, last: res.done }])
      setPhase('asking')
    } catch (e) {
      if (!alive.current || run.current !== mine) return
      setPhase('level') // back to the picker so the depth can be changed
      fail(e)
    }
  }

  const finish = async (answers: GrillAnswer[]) => {
    const mine = ++run.current
    retry.current = () => void finish(answers)
    setError(null)
    setPhase('finishing')
    try {
      const res = await finishM.mutateAsync({ context: ctx.current ?? getContext(), level, text, answers })
      if (!alive.current || run.current !== mine) return
      setResult(res)
      setPhase('summary')
    } catch (e) {
      if (!alive.current || run.current !== mine) return
      fail(e)
    }
  }

  /** Send the current round: Shallow goes to the summary, In depth asks for the next round (or finishes when the server is done) */
  const sendRound = async () => {
    if (!current) return
    const answers = allAnswers(rounds)
    if (level === 'shallow' || current.last) return void finish(answers)
    const mine = ++run.current
    retry.current = () => void sendRound()
    setError(null)
    setPhase('loading')
    try {
      const res = await questionsM.mutateAsync({ context: ctx.current ?? getContext(), level, text, rounds: wireRounds(rounds) })
      if (!alive.current || run.current !== mine) return
      if (res.questions.length === 0) return void finish(answers)
      // a `done` round that still has questions is the last one: ask them, then finish
      setRounds((rs) => [...rs, { n: res.round ?? current.n + 1, questions: res.questions, picks: {}, last: res.done }])
      setPhase('asking')
    } catch (e) {
      if (!alive.current || run.current !== mine) return
      setPhase('asking') // back to the round, which is still there
      fail(e)
    }
  }

  const research = async (q: GrillQuestion) => {
    const mine = run.current
    setResearchError(null)
    setResearching(q.id)
    try {
      const res = await researchM.mutateAsync({ context: ctx.current ?? getContext(), question: q, text })
      if (!alive.current || run.current !== mine) return
      update(q, () => ({ research: res, useResearch: false }))
    } catch (e) {
      if (!alive.current || run.current !== mine) return
      setResearchError(e instanceof Error ? e.message : 'Unknown error')
    } finally {
      if (alive.current && run.current === mine) setResearching(null)
    }
  }

  const cancelResearch = () => {
    run.current++ // the answer to the abandoned request is dropped
    setResearching(null)
  }

  const cancel = () => {
    run.current++ // drop whatever is still in flight
    onClose()
  }

  /** Change the current round's pick of a question */
  const update = (q: GrillQuestion, patch: (cur: Pick) => Partial<Pick>) =>
    setRounds((rs) => rs.map((r, i) => (i === rs.length - 1 ? { ...r, picks: { ...r.picks, [q.id]: { ...(r.picks[q.id] ?? EMPTY), ...patch(r.picks[q.id] ?? EMPTY) } } } : r)))

  const acceptSuggestion = (q: GrillQuestion, r: GrillResearchResponse) => {
    const fits = r.suggested_option_id && q.options.some((o) => o.id === r.suggested_option_id)
    update(q, () => (fits ? { choice: r.suggested_option_id, useResearch: true } : { choice: CUSTOM, custom: r.answer, useResearch: true }))
  }

  const busy = phase === 'loading' || phase === 'finishing'
  const showRound = current && (phase === 'asking' || busy)

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Escape') e.stopPropagation() // closing is the × button: a stray key never loses answers
    if (phase !== 'level' || e.ctrlKey || e.metaKey || e.altKey) return
    if (e.key === '1' || e.key === '2') {
      e.preventDefault()
      setLevel(GRILL_LEVELS[Number(e.key) - 1].id)
    } else if (e.key === 'Enter' && !(e.target as HTMLElement).closest('button')) {
      e.preventDefault()
      void start()
    }
  }

  return (
    <div ref={root} tabIndex={-1} role="group" aria-label="Grill me" data-testid="grill-flow" onKeyDown={onKeyDown} className="@container w-full min-w-0 rounded-xl outline-none border bg-card p-3 text-sm shadow-xs">
      <div className="mb-2 flex items-center justify-between gap-2">
        <p className="inline-flex items-center gap-1.5 text-xs font-medium tracking-wide text-muted-foreground uppercase">
          <FlameIcon className="size-3.5" aria-hidden /> Grill me
        </p>
        <Button type="button" variant="ghost" size="icon-sm" aria-label="Close grill me" data-testid="grill-close" onClick={cancel} className="max-md:size-11">
          <XIcon />
        </Button>
      </div>

      {error && (
        <div role="alert" className="mb-2 space-y-2" data-testid="grill-error">
          <p className="break-words text-status-fail-text">Could not get an answer: {error}</p>
          <Button type="button" variant="outline" size="sm" onClick={() => retry.current?.()} data-testid="grill-retry" className="max-md:min-h-11">
            <RotateCcwIcon /> Retry
          </Button>
        </div>
      )}

      {phase === 'level' && (
        <fieldset className="space-y-2">
          <legend className="mb-2 text-sm font-medium">How hard should I grill?</legend>
          {text.trim() && <p className="mb-2 line-clamp-3 text-xs break-words text-muted-foreground">Starting from: “{text.trim()}”</p>}
          <div className="grid grid-cols-1 gap-2 @xs:grid-cols-2">
            {GRILL_LEVELS.map((l, i) => (
              <label
                key={l.id}
                className="flex min-h-11 cursor-pointer flex-col rounded-lg border p-2.5 has-checked:border-primary has-checked:bg-primary/5 has-focus-visible:ring-2 has-focus-visible:ring-ring"
              >
                <input type="radio" name="grill-level" value={l.id} checked={level === l.id} onChange={() => setLevel(l.id)} className="sr-only" data-testid={`grill-level-${l.id}`} />
                <span className="font-medium"><span aria-hidden className="mr-1.5 text-muted-foreground tabular-nums">{i + 1}</span>{l.label}</span>
                <span className="text-xs text-muted-foreground">{l.hint}</span>
              </label>
            ))}
          </div>
          <Button type="button" size="sm" onClick={() => void start()} data-testid="grill-start" className="mt-1 max-md:min-h-11">
            <FlameIcon /> Start grilling
          </Button>
          <p className="text-xs text-muted-foreground" data-testid="grill-credit">
            Method: <a href={METHOD_URL} target="_blank" rel="noreferrer" className="underline underline-offset-2"><em>grilling</em></a> by Matt Pocock
          </p>
          <p className="hidden text-xs text-muted-foreground [@media(hover:hover)]:block" data-testid="grill-key-hint">1 / 2 pick · Enter starts</p>
        </fieldset>
      )}

      {busy && !error && (
        <p className="mb-2 inline-flex items-center gap-2 text-muted-foreground" data-testid="grill-pending" role="status">
          <LoaderCircleIcon className="size-4 animate-spin motion-reduce:animate-none" aria-hidden />
          {phase === 'finishing' ? 'The planner is summarizing your answers…' : current ? 'The planner is preparing the next round…' : 'The planner is preparing questions…'}
        </p>
      )}

      {showRound && (
        <>
          <p role="status" className="sr-only" data-testid="grill-round-status">{roundTitle(current.n, current.questions.length)}</p>
          <GrillRound
            key={current.n}
            round={current}
            previous={rounds.slice(0, -1)}
            level={level}
            maxRounds={level === 'in_depth' ? DEFAULT_MAX_ROUNDS : null}
            busy={busy}
            onPick={(q, choice) => update(q, (cur) => ({ choice, useResearch: cur.useResearch && cur.research?.suggested_option_id === choice }))}
            onCustomText={(q, t) => update(q, () => ({ custom: t, useResearch: false }))}
            onSend={() => void sendRound()}
            onFinishNow={() => void finish(allAnswers(rounds))}
            research={{ busyId: researching, error: researchError, run: (q) => void research(q), cancel: cancelResearch, accept: acceptSuggestion }}
          />
        </>
      )}

      {phase === 'summary' && result && (
        <div className="space-y-3" data-testid="grill-summary">
          <div>
            <p className="mb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">Summary</p>
            <p className="break-words whitespace-pre-wrap">{result.summary}</p>
          </div>
          <div>
            <p className="mb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">Your answers</p>
            <GrillAnswers rounds={rounds} />
          </div>
          {result.suggestions.length > 0 && (
            <div>
              <p className="mb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">Suggested improvements</p>
              <ul className="list-disc space-y-1 pl-5" data-testid="grill-suggestions">
                {result.suggestions.map((s, i) => <li key={i} className="break-words">{s}</li>)}
              </ul>
            </div>
          )}
          {canApply(result) ? (
            <div className="space-y-2 rounded-lg border bg-muted/30 p-2.5" data-testid="grill-proposal">
              <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{result.brief ? 'Design brief' : 'Proposed change'}</p>
              {preview(result)}
              {stale && (
                <p className="text-xs text-status-fail-text" data-testid="grill-stale">
                  This changed since you started. Applying replaces your newer edits.
                </p>
              )}
              <p className="text-xs text-muted-foreground">Nothing is applied until you approve.</p>
              <div className="flex flex-wrap gap-2">
                <Button type="button" size="sm" className="max-md:min-h-11" onClick={() => { onApply(result); setPhase('applied') }} data-testid="grill-approve">
                  <CheckIcon /> {stale ? 'Approve anyway' : applyLabel}
                </Button>
                <Button type="button" size="sm" variant="outline" className="max-md:min-h-11" onClick={cancel} data-testid="grill-discard">
                  Discard
                </Button>
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              <p className="text-xs text-muted-foreground" data-testid="grill-no-proposal">No change was proposed, so there is nothing to apply.</p>
              <Button type="button" size="sm" variant="outline" className="max-md:min-h-11" onClick={cancel} data-testid="grill-discard">Done</Button>
            </div>
          )}
        </div>
      )}

      {phase === 'applied' && (
        <div className="space-y-2" data-testid="grill-applied">
          <p className="inline-flex items-center gap-1.5"><CheckIcon className="size-4" aria-hidden /> Applied.</p>
          <div><Button type="button" size="sm" variant="outline" className="max-md:min-h-11" onClick={cancel} data-testid="grill-done">Done</Button></div>
        </div>
      )}
    </div>
  )
}
