import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { CheckIcon, SendIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { GrillLevel, GrillQuestion } from '@/lib/api/types'
import { CUSTOM, EMPTY, answered, answeredCount, roundTitle, type RoundState } from './grill-model'
import { GrillQuestionView, type ResearchControl } from './GrillQuestion'
import { RoundAnswers } from './GrillSummary'

const KEY_HINT = '↑ ↓ move · 1–9 pick · Enter pick and go on · ← → questions · Esc leaves the text box'
const TAB = 'inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center gap-1 rounded-md border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring aria-selected:border-primary aria-selected:bg-primary/5 aria-selected:font-medium md:min-h-9'

/** Earlier rounds, collapsed to "Round 1 · 4 answered"; read-only when opened */
function PastRound({ round }: { round: RoundState }) {
  const [open, setOpen] = useState(false)
  const id = `grill-past-${round.n}`
  return (
    <div className="rounded-lg border" data-testid={`grill-past-${round.n}`}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
        className="flex min-h-11 w-full items-center justify-between gap-2 rounded-lg px-2.5 text-left text-xs text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
        data-testid={`grill-past-toggle-${round.n}`}
      >
        <span>Round {round.n} · {answeredCount(round)} answered</span>
        <span aria-hidden>{open ? '−' : '+'}</span>
      </button>
      {open && <div id={id} className="border-t p-2.5"><RoundAnswers round={round} /></div>}
    </div>
  )
}

/**
 * A round: a strip of question tabs plus Review. Keys work while focus is in here and never while typing in a text box:
 * up/down move between options, 1-9 pick, Enter picks the focused option and goes on (on Review it sends the round),
 * left/right change tab. Esc leaves the text box and never closes anything.
 */
export function GrillRound({
  round, previous, level, maxRounds, busy, onPick, onCustomText, onSend, onFinishNow, research,
}: {
  round: RoundState
  previous: RoundState[]
  level: GrillLevel
  maxRounds: number | null
  busy: boolean
  onPick: (q: GrillQuestion, choice: string) => void
  onCustomText: (q: GrillQuestion, text: string) => void
  onSend: () => void
  onFinishNow: () => void
  research: ResearchControl
}) {
  const qs = round.questions
  const n = qs.length // the Review tab has index n
  const [tab, setTab] = useState(0)
  const [focusIdx, setFocusIdx] = useState(0)
  const [wantCustom, setWantCustom] = useState(false)
  const panel = useRef<HTMLDivElement>(null)
  const focusRef = useRef(0)
  const q = qs[tab] as GrillQuestion | undefined
  const pick = (q && round.picks[q.id]) || EMPTY

  const goTab = (i: number) => {
    const next = Math.max(0, Math.min(n, i))
    const target = qs[next]
    const chosen = target ? target.options.findIndex((o) => o.id === round.picks[target.id]?.choice) : -1
    const idx = chosen >= 0 ? chosen : round.picks[target?.id ?? '']?.choice === CUSTOM && target ? target.options.length : 0
    focusRef.current = idx
    setFocusIdx(idx)
    setTab(next)
  }

  useEffect(() => {
    const p = panel.current
    if (!p) return
    const el = tab < n ? p.querySelector<HTMLElement>(`[data-opt="${focusRef.current}"]`) : p
    el?.focus({ preventScroll: true })
    el?.scrollIntoView?.({ block: 'nearest' })
  }, [tab, n])

  // a failed round request returns here without remounting: take focus back from the flow root
  const wasBusy = useRef(busy)
  useEffect(() => {
    if (wasBusy.current && !busy) {
      const p = panel.current
      const el = p && tab < n ? p.querySelector<HTMLElement>(`[data-opt="${focusRef.current}"]`) : p
      el?.focus({ preventScroll: true })
    }
    wasBusy.current = busy
  }, [busy, tab, n])

  useEffect(() => {
    if (!wantCustom) return
    panel.current?.querySelector<HTMLElement>('textarea')?.focus()
    setWantCustom(false)
  }, [wantCustom, pick.choice])

  const choose = (i: number) => {
    if (!q) return
    focusRef.current = i
    setFocusIdx(i)
    if (i === q.options.length) {
      onPick(q, CUSTOM)
      setWantCustom(true)
    } else {
      onPick(q, q.options[i].id)
      panel.current?.querySelector<HTMLElement>(`[data-opt="${i}"]`)?.focus({ preventScroll: true })
    }
  }

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return
    const t = e.target as HTMLElement
    if (t.closest('textarea, input, select, [contenteditable]:not([contenteditable="false"])')) {
      // typing keeps its own keys; Esc only leaves the box (the text stays) and never closes the flow
      if (e.key === 'Escape' && q && t.matches('textarea')) {
        e.preventDefault()
        e.stopPropagation()
        const i = q.options.length
        focusRef.current = i
        setFocusIdx(i)
        panel.current?.querySelector<HTMLElement>(`[data-opt="${i}"]`)?.focus({ preventScroll: true })
      }
      return
    }
    if (busy) return
    const onButton = t.closest('button') !== null
    const onTab = t.closest('[role="tab"]') !== null
    const total = q ? q.options.length + 1 : 0
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault()
      goTab(tab + (e.key === 'ArrowRight' ? 1 : -1))
    } else if (q && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
      e.preventDefault()
      const i = Math.max(0, Math.min(total - 1, focusIdx + (e.key === 'ArrowDown' ? 1 : -1)))
      focusRef.current = i
      setFocusIdx(i)
      panel.current?.querySelector<HTMLElement>(`[data-opt="${i}"]`)?.focus({ preventScroll: true })
    } else if (q && /^[1-9]$/.test(e.key) && (!onButton || onTab)) {
      const i = Number(e.key) - 1
      if (i < total) {
        e.preventDefault()
        choose(i)
      }
    } else if (e.key === 'Enter' && !onButton) {
      e.preventDefault()
      if (!q) {
        onSend()
      } else if (focusIdx === q.options.length && !answered(pick)) {
        choose(focusIdx) // "Something else…" with no text yet: open the box instead of going on
      } else {
        if (focusIdx < q.options.length) onPick(q, q.options[focusIdx].id)
        goTab(tab + 1)
      }
    } else if (e.key === 'Escape') {
      e.stopPropagation() // Esc does nothing here; the host must not close either
    }
  }

  const reviewRows = qs.map((x, i) => ({ q: x, i, a: answered(round.picks[x.id] ?? EMPTY) }))

  return (
    <div onKeyDown={onKeyDown} className="space-y-3" data-testid="grill-round">
      {previous.length > 0 && (
        <div className="space-y-1.5" data-testid="grill-past-rounds">
          {previous.map((r) => <PastRound key={r.n} round={r} />)}
        </div>
      )}
      <p className="text-xs font-medium text-muted-foreground" data-testid="grill-round-header">
        {roundTitle(round.n, n)}{level === 'in_depth' && maxRounds ? ` · up to ${maxRounds} rounds` : ''}
      </p>
      <div role="tablist" aria-label="Questions" className="flex gap-1.5 overflow-x-auto pb-1" data-testid="grill-tabs">
        {qs.map((x, i) => (
          <button
            key={x.id}
            type="button"
            role="tab"
            id={`grill-tab-${i}`}
            aria-selected={tab === i}
            aria-controls="grill-panel"
            tabIndex={tab === i ? 0 : -1}
            onClick={() => goTab(i)}
            data-testid={`grill-tab-${i}`}
            className={TAB}
          >
            Q{i + 1}{answered(round.picks[x.id] ?? EMPTY) && <CheckIcon className="size-3.5" aria-label="answered" />}
          </button>
        ))}
        <button
          type="button"
          role="tab"
          id="grill-tab-review"
          aria-selected={tab === n}
          aria-controls="grill-panel"
          tabIndex={tab === n ? 0 : -1}
          onClick={() => goTab(n)}
          data-testid="grill-tab-review"
          className={TAB}
        >
          Review
        </button>
      </div>

      <div
        ref={panel}
        id="grill-panel"
        role="tabpanel"
        aria-labelledby={tab === n ? 'grill-tab-review' : `grill-tab-${tab}`}
        tabIndex={-1}
        className="min-w-0 space-y-3 outline-none"
        data-testid={tab === n ? 'grill-review' : 'grill-panel'}
      >
        {q ? (
          <GrillQuestionView
            key={q.id}
            q={q}
            pick={pick}
            focusIdx={focusIdx}
            onChoose={choose}
            onCustomText={(text) => onCustomText(q, text)}
            research={research}
            onNext={() => goTab(tab + 1)}
            nextLabel={tab + 1 >= n ? 'Review' : 'Next'}
          />
        ) : (
          <>
            <ul className="space-y-1.5" data-testid="grill-review-list">
              {reviewRows.map(({ q: x, i, a }) => (
                <li key={x.id} className="break-words">
                  <span className="text-muted-foreground">Q{i + 1} · {x.text}</span>
                  <br />
                  <span className={a ? 'font-medium' : 'text-muted-foreground italic'} data-testid={`grill-review-answer-${i}`}>
                    {a ? reviewAnswer(x, round) : 'Skipped'}
                  </span>
                </li>
              ))}
            </ul>
            <div className="flex flex-wrap gap-2">
              <Button type="button" size="sm" onClick={onSend} disabled={busy} data-testid="grill-send" className="max-md:min-h-11">
                <SendIcon /> Send round
              </Button>
              <Button type="button" size="sm" variant="outline" onClick={onFinishNow} disabled={busy} data-testid="grill-finish-now" className="max-md:min-h-11">
                Finish now
              </Button>
            </div>
          </>
        )}
      </div>
      <p className="hidden text-xs text-muted-foreground [@media(hover:hover)]:block" data-testid="grill-key-hint">{KEY_HINT}</p>
    </div>
  )
}

function reviewAnswer(q: GrillQuestion, round: RoundState): string {
  const p = round.picks[q.id] ?? EMPTY
  return q.options.find((o) => o.id === p.choice)?.label ?? p.custom.trim()
}
