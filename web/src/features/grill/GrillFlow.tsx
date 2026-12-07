import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowLeftIcon, CheckIcon, FlameIcon, LoaderCircleIcon, MicroscopeIcon, RotateCcwIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { useGrillFinish, useGrillQuestions, useGrillResearch } from '@/hooks/use-runtime'
import type { GrillAnswer, GrillContext, GrillFinishResponse, GrillLevel, GrillQuestion, GrillResearchResponse } from '@/lib/api/types'

const GRILL_LEVELS: { id: GrillLevel; label: string; count: number; hint: string }[] = [
  { id: 'quick', label: 'Quick', count: 3, hint: 'The big gaps only' },
  { id: 'normal', label: 'Normal', count: 6, hint: 'A solid review' },
  { id: 'deep', label: 'Deep', count: 10, hint: 'Leave nothing unasked' },
]
const DEFAULT_GRILL_LEVEL: GrillLevel = 'normal'
const CUSTOM = '__custom__'
const COSTLY_HINT = 'Uses the Einstein model with web access: slower and costs more than a normal answer.'

interface Pick {
  choice: string | null // an option id, CUSTOM, or null (not answered)
  custom: string
  research?: GrillResearchResponse
  useResearch: boolean // the person accepted the research (its notes go to the summary)
}
const EMPTY: Pick = { choice: null, custom: '', useResearch: false }

type Phase = 'level' | 'loading' | 'asking' | 'finishing' | 'summary' | 'applied'

const answered = (p: Pick) => (p.choice === CUSTOM ? p.custom.trim().length > 0 : p.choice !== null)

function toAnswer(q: GrillQuestion, p: Pick): GrillAnswer | null {
  if (!answered(p)) return null
  const option = q.options.find((o) => o.id === p.choice)
  const notes = p.useResearch ? p.research?.context_notes.trim() : ''
  const source: GrillAnswer['source'] = p.useResearch ? 'research' : option ? 'option' : 'custom'
  return { question: q.text, answer: option ? option.label : p.custom.trim(), source, ...(notes ? { notes } : {}) }
}

/**
 * "Grill me": the planner interviews the person (level, then one question at a time with selectable options and an
 * optional costly "Deep research"), then shows a summary and a proposal. Nothing is applied until `onApply` is
 * triggered by the person's approval. State lives here; closing resets everything.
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
  const [questions, setQuestions] = useState<GrillQuestion[]>([])
  const [picks, setPicks] = useState<Record<string, Pick>>({})
  const [index, setIndex] = useState(0)
  const [result, setResult] = useState<GrillFinishResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [researchError, setResearchError] = useState<string | null>(null)
  const [researching, setResearching] = useState<string | null>(null) // question id
  const ctx = useRef<GrillContext | null>(null)
  const alive = useRef(true)
  const run = useRef(0) // bumped by every start / cancel, so an answer to an older request is dropped
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  useEffect(() => {
    root.current?.scrollIntoView?.({ block: 'nearest' })
    root.current?.focus({ preventScroll: true }) // keep keyboard and screen-reader users in the flow
  }, [phase, index])

  const fail = (e: unknown) => setError(e instanceof Error ? e.message : 'Unknown error')

  const start = async () => {
    const mine = ++run.current
    setError(null)
    setPhase('loading')
    try {
      ctx.current = getContext()
      const res = await questionsM.mutateAsync({ context: ctx.current, level, text })
      if (!alive.current || run.current !== mine) return
      setQuestions(res.questions)
      setPicks({})
      setIndex(0)
      setPhase('asking')
    } catch (e) {
      if (!alive.current || run.current !== mine) return
      setPhase('level') // back to the picker so the level can be changed
      fail(e)
    }
  }

  const finish = async (qs = questions, ps = picks) => {
    const mine = ++run.current
    const answers = qs.map((q) => toAnswer(q, ps[q.id] ?? EMPTY)).filter((a): a is GrillAnswer => a !== null)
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

  const research = async (q: GrillQuestion) => {
    const mine = run.current
    setResearchError(null)
    setResearching(q.id)
    try {
      const res = await researchM.mutateAsync({ context: ctx.current ?? getContext(), question: q, text })
      if (!alive.current || run.current !== mine) return
      setPicks((cur) => ({ ...cur, [q.id]: { ...(cur[q.id] ?? EMPTY), research: res, useResearch: false } }))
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

  const update = (q: GrillQuestion, patch: Partial<Pick>) =>
    setPicks((cur) => ({ ...cur, [q.id]: { ...(cur[q.id] ?? EMPTY), ...patch } }))

  const acceptSuggestion = (q: GrillQuestion, r: GrillResearchResponse) => {
    const fits = r.suggested_option_id && q.options.some((o) => o.id === r.suggested_option_id)
    update(q, fits ? { choice: r.suggested_option_id, useResearch: true } : { choice: CUSTOM, custom: r.answer, useResearch: true })
  }

  const q = questions[index]
  const pick = (q && picks[q.id]) || EMPTY
  const last = index === questions.length - 1
  const answeredCount = questions.filter((x) => answered(picks[x.id] ?? EMPTY)).length
  const busy = phase === 'loading' || phase === 'finishing'

  const next = () => {
    if (last) void finish()
    else setIndex((i) => i + 1)
  }
  const skip = () => {
    if (!q) return
    const ps = { ...picks, [q.id]: EMPTY }
    setPicks(ps)
    if (last) void finish(questions, ps)
    else setIndex((i) => i + 1)
  }

  return (
    <div ref={root} tabIndex={-1} role="group" aria-label="Grill me" data-testid="grill-flow" className="@container w-full rounded-xl outline-none border bg-card p-3 text-sm shadow-xs">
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
          <Button type="button" variant="outline" size="sm" onClick={() => void (phase === 'finishing' || result ? finish() : start())} data-testid="grill-retry" className="max-md:min-h-11">
            <RotateCcwIcon /> Retry
          </Button>
        </div>
      )}

      {phase === 'level' && (
        <fieldset className="space-y-2">
          <legend className="mb-2 text-sm font-medium">How hard should I grill?</legend>
          {text.trim() && <p className="mb-2 line-clamp-3 text-xs break-words text-muted-foreground">Starting from: “{text.trim()}”</p>}
          <div className="grid grid-cols-1 gap-2 @xs:grid-cols-3">
            {GRILL_LEVELS.map((l) => (
              <label
                key={l.id}
                className="flex min-h-11 cursor-pointer flex-col rounded-lg border p-2.5 has-checked:border-primary has-checked:bg-primary/5 has-focus-visible:ring-2 has-focus-visible:ring-ring"
              >
                <input type="radio" name="grill-level" value={l.id} checked={level === l.id} onChange={() => setLevel(l.id)} className="sr-only" data-testid={`grill-level-${l.id}`} />
                <span className="font-medium">{l.label} <span className="font-normal text-muted-foreground">· {l.count} questions</span></span>
                <span className="text-xs text-muted-foreground">{l.hint}</span>
              </label>
            ))}
          </div>
          <Button type="button" size="sm" onClick={() => void start()} data-testid="grill-start" className="mt-1 max-md:min-h-11">
            <FlameIcon /> Start grilling
          </Button>
        </fieldset>
      )}

      {busy && !error && (
        <p className="inline-flex items-center gap-2 text-muted-foreground" data-testid="grill-pending" role="status">
          <LoaderCircleIcon className="size-4 animate-spin motion-reduce:animate-none" aria-hidden />
          {phase === 'loading' ? 'The planner is preparing questions…' : 'The planner is summarizing your answers…'}
        </p>
      )}

      {phase === 'asking' && q && (
        <div className="space-y-3">
          <p className="text-xs text-muted-foreground" data-testid="grill-progress">Question {index + 1} of {questions.length}</p>
          <fieldset className="space-y-2">
            <legend className="font-medium break-words" data-testid="grill-question">{q.text}</legend>
            {q.why && <p className="text-xs break-words text-muted-foreground">{q.why}</p>}
            {[...q.options.map((o) => ({ id: o.id, label: o.label })), { id: CUSTOM, label: 'Something else…' }].map((o) => (
              <label
                key={o.id}
                className="flex min-h-11 cursor-pointer items-start gap-2 rounded-lg border p-2.5 has-checked:border-primary has-checked:bg-primary/5 has-focus-visible:ring-2 has-focus-visible:ring-ring md:min-h-9"
              >
                <input
                  type="radio"
                  name={`grill-${q.id}`}
                  value={o.id}
                  checked={pick.choice === o.id}
                  onChange={() => update(q, { choice: o.id, useResearch: pick.useResearch && pick.research?.suggested_option_id === o.id })}
                  className="mt-0.5 size-4 shrink-0 accent-primary"
                  data-testid={o.id === CUSTOM ? 'grill-option-custom' : `grill-option-${o.id}`}
                />
                <span className="break-words">{o.label}</span>
              </label>
            ))}
            {pick.choice === CUSTOM && (
              <Textarea
                aria-label="Your answer"
                data-testid="grill-custom"
                value={pick.custom}
                rows={2}
                maxLength={1500}
                placeholder="Your answer"
                onChange={(e) => update(q, { custom: e.target.value, useResearch: false })}
                className="min-h-16"
              />
            )}
          </fieldset>

          <div className="space-y-1.5 rounded-lg border border-dashed p-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={researching !== null}
                onClick={() => void research(q)}
                data-testid="grill-research"
                title={COSTLY_HINT}
                aria-describedby="grill-costly-hint"
                className="max-md:min-h-11"
              >
                {researching === q.id ? <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" /> : <MicroscopeIcon />}
                {researching === q.id ? 'Researching (up to a few minutes)…' : pick.research ? 'Research again' : 'Deep research'}
                <span data-testid="grill-costly" className="ml-1 rounded-full bg-status-fail/10 px-1.5 text-[11px] font-medium text-status-fail-text">Costly</span>
              </Button>
              {researching === q.id && (
                <Button type="button" variant="ghost" size="sm" onClick={cancelResearch} data-testid="grill-research-cancel" className="max-md:min-h-11">
                  Cancel
                </Button>
              )}
              <span id="grill-costly-hint" className="text-xs text-muted-foreground">{COSTLY_HINT}</span>
            </div>
            {researchError && <p role="alert" className="text-xs break-words text-status-fail-text" data-testid="grill-research-error">Deep research failed: {researchError}</p>}
            {pick.research && (
              <div className="space-y-2 text-xs" data-testid="grill-research-result">
                <p className="font-medium text-foreground">Suggested answer</p>
                <p className="break-words whitespace-pre-wrap">{pick.research.answer}</p>
                {pick.research.context_notes && <p className="break-words whitespace-pre-wrap text-muted-foreground">{pick.research.context_notes}</p>}
                <Button
                  type="button"
                  size="sm"
                  variant={pick.useResearch ? 'secondary' : 'default'}
                  onClick={() => acceptSuggestion(q, pick.research as GrillResearchResponse)}
                  data-testid="grill-use-research"
                  className="max-md:min-h-11"
                >
                  {pick.useResearch ? <CheckIcon /> : null} {pick.useResearch ? 'Using this answer' : 'Use this answer'}
                </Button>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="ghost" size="sm" disabled={index === 0} onClick={() => setIndex((i) => i - 1)} data-testid="grill-back" className="max-md:min-h-11">
              <ArrowLeftIcon /> Back
            </Button>
            <Button type="button" variant="ghost" size="sm" onClick={skip} disabled={last && answeredCount === 0 && !answered(pick)} data-testid="grill-skip" className="max-md:min-h-11">
              {answered(pick) ? 'Skip (clear answer)' : 'Skip'}
            </Button>
            <Button type="button" size="sm" disabled={!answered(pick)} onClick={next} data-testid="grill-next" className="ml-auto max-md:min-h-11">
              {last ? 'Finish' : 'Next'}
            </Button>
          </div>
        </div>
      )}

      {phase === 'summary' && result && (
        <div className="space-y-3" data-testid="grill-summary">
          <div>
            <p className="mb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">Summary</p>
            <p className="break-words whitespace-pre-wrap">{result.summary}</p>
          </div>
          <div>
            <p className="mb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">Your answers</p>
            <ul className="space-y-1.5" data-testid="grill-answers">
              {questions.map((x) => {
                const a = toAnswer(x, picks[x.id] ?? EMPTY)
                return (
                  <li key={x.id} className="break-words">
                    <span className="text-muted-foreground">{x.text}</span>
                    <br />
                    <span className={a ? 'font-medium' : 'text-muted-foreground italic'}>{a ? a.answer : 'Skipped'}</span>
                  </li>
                )
              })}
            </ul>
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
                <Button type="button" size="sm" onClick={() => { onApply(result); setPhase('applied') }} data-testid="grill-approve" className="max-md:min-h-11">
                  <CheckIcon /> {stale ? 'Approve anyway' : applyLabel}
                </Button>
                <Button type="button" size="sm" variant="outline" onClick={cancel} data-testid="grill-discard" className="max-md:min-h-11">
                  Discard
                </Button>
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              <p className="text-xs text-muted-foreground" data-testid="grill-no-proposal">No change was proposed, so there is nothing to apply.</p>
              <Button type="button" size="sm" variant="outline" onClick={cancel} data-testid="grill-discard" className="max-md:min-h-11">Done</Button>
            </div>
          )}
        </div>
      )}

      {phase === 'applied' && (
        <div className="space-y-2" data-testid="grill-applied">
          <p className="inline-flex items-center gap-1.5"><CheckIcon className="size-4" aria-hidden /> Applied.</p>
          <div><Button type="button" size="sm" variant="outline" onClick={cancel} data-testid="grill-done" className="max-md:min-h-11">Done</Button></div>
        </div>
      )}
    </div>
  )
}
