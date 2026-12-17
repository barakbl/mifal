import { ArrowRightIcon, CheckIcon, LoaderCircleIcon, MicroscopeIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import type { GrillQuestion as Question, GrillResearchResponse } from '@/lib/api/types'
import { CUSTOM, recommendedId, runnerUpId, whyOf, type Pick } from './grill-model'

const COSTLY_HINT = 'Uses the Einstein model with web access: slower and costs more than a normal answer.'

export interface ResearchControl {
  busyId: string | null // the question being researched
  error: string | null
  run: (q: Question) => void
  cancel: () => void
  accept: (q: Question, r: GrillResearchResponse) => void
}

function Badge({ kind, id }: { kind: 'recommended' | 'runner_up'; id: string }) {
  return (
    <span
      data-testid={`grill-badge-${id}`}
      className={`shrink-0 rounded-full px-1.5 text-[11px] font-medium ${kind === 'recommended' ? 'bg-primary/10 text-primary' : 'bg-muted text-muted-foreground'}`}
    >
      {kind === 'recommended' ? 'Recommended' : 'Runner-up'}
    </span>
  )
}

/** One question: a radiogroup of numbered options (nothing checked in advance), "Something else…" last, and Deep research */
export function GrillQuestionView({
  q, pick, focusIdx, onChoose, onCustomText, research, onNext, nextLabel,
}: {
  q: Question
  pick: Pick
  focusIdx: number
  onChoose: (i: number) => void // the person picked option i (0-based; the last one is Something else…)
  onCustomText: (text: string) => void
  research: ResearchControl
  onNext: () => void // move on to the next tab, for pointer and touch users
  nextLabel: string
}) {
  const rows = [...q.options.map((o) => ({ id: o.id, label: o.label, why: whyOf(q, o.id) })), { id: CUSTOM, label: 'Something else…', why: '' }]
  const r = pick.research
  const labelOf = (id: string | null | undefined) => q.options.find((o) => o.id === id)?.label
  const suggested = labelOf(r?.suggested_option_id)
  const runnerUp = labelOf(r?.runner_up_option_id)
  return (
    <div className="space-y-3">
      <div role="radiogroup" aria-labelledby={`grill-q-${q.id}`} className="space-y-2">
        <p id={`grill-q-${q.id}`} className="font-medium break-words" data-testid="grill-question">{q.text}</p>
        {q.why && <p className="text-xs break-words text-muted-foreground">{q.why}</p>}
        {rows.map((o, i) => {
          const kind = o.id === recommendedId(q) ? 'recommended' : o.id === runnerUpId(q) ? 'runner_up' : null
          const checked = pick.choice === o.id
          return (
            <div
              key={o.id}
              role="radio"
              aria-checked={checked}
              tabIndex={i === focusIdx ? 0 : -1}
              data-opt={i}
              data-testid={o.id === CUSTOM ? 'grill-option-custom' : `grill-option-${o.id}`}
              onClick={() => onChoose(i)}
              className="flex min-h-11 cursor-pointer items-start gap-2 rounded-lg border p-2.5 outline-none aria-checked:border-primary aria-checked:bg-primary/5 focus-visible:ring-2 focus-visible:ring-ring md:min-h-9"
            >
              <span aria-hidden className="mt-px flex size-5 shrink-0 items-center justify-center rounded border text-xs text-muted-foreground tabular-nums">{i + 1}</span>
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="break-words">{o.label}</span>
                  {kind && <Badge kind={kind} id={o.id} />}
                </span>
                {kind && o.why && <span className="block text-xs break-words text-muted-foreground" data-testid={`grill-why-${o.id}`}>{o.why}</span>}
              </span>
              {checked && <CheckIcon className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />}
            </div>
          )
        })}
        {pick.choice === CUSTOM && (
          <Textarea
            aria-label="Your answer"
            data-testid="grill-custom"
            value={pick.custom}
            rows={2}
            maxLength={1500}
            placeholder="Your answer"
            onChange={(e) => onCustomText(e.target.value)}
            className="min-h-16"
          />
        )}
        <Button type="button" size="sm" onClick={onNext} data-testid="grill-next" className="max-md:min-h-11">
          {nextLabel} <ArrowRightIcon />
        </Button>
      </div>

      <div className="space-y-1.5 rounded-lg border border-dashed p-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={research.busyId !== null}
            onClick={() => research.run(q)}
            data-testid="grill-research"
            aria-describedby="grill-costly-hint"
            className="max-md:min-h-11"
          >
            {research.busyId === q.id ? <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" /> : <MicroscopeIcon />}
            {research.busyId === q.id ? 'Researching (up to a few minutes)…' : r ? 'Research again' : 'Deep research'}
            <span data-testid="grill-costly" className="ml-1 rounded-full bg-status-fail/10 px-1.5 text-[11px] font-medium text-status-fail-text">Costly</span>
          </Button>
          {research.busyId === q.id && (
            <Button type="button" variant="ghost" size="sm" onClick={research.cancel} data-testid="grill-research-cancel" className="max-md:min-h-11">
              Cancel
            </Button>
          )}
          <span id="grill-costly-hint" className="text-xs text-muted-foreground">{COSTLY_HINT}</span>
        </div>
        {research.error && <p role="alert" className="text-xs break-words text-status-fail-text" data-testid="grill-research-error">Deep research failed: {research.error}</p>}
        {r && (
          <div className="space-y-2 text-xs" data-testid="grill-research-result">
            <p className="font-medium text-foreground">Suggested answer</p>
            {suggested && (
              <p className="break-words" data-testid="grill-research-suggested">
                <span className="font-medium">{suggested}</span>
                {whyOf(q, r.suggested_option_id ?? '') && <span className="text-muted-foreground"> · {whyOf(q, r.suggested_option_id ?? '')}</span>}
              </p>
            )}
            <p className="break-words whitespace-pre-wrap">{r.answer}</p>
            {runnerUp && (
              <p className="break-words" data-testid="grill-research-runner-up">
                <span className="text-muted-foreground">Runner-up: </span>
                <span className="font-medium">{runnerUp}</span>
                {r.runner_up_why && <span className="text-muted-foreground"> · {r.runner_up_why}</span>}
              </p>
            )}
            {r.context_notes && <p className="break-words whitespace-pre-wrap text-muted-foreground">{r.context_notes}</p>}
            <Button
              type="button"
              size="sm"
              variant={pick.useResearch ? 'secondary' : 'default'}
              onClick={() => research.accept(q, r)}
              data-testid="grill-use-research"
              className="max-md:min-h-11"
            >
              {pick.useResearch ? <CheckIcon /> : null} {pick.useResearch ? 'Using this answer' : 'Use this answer'}
            </Button>
          </div>
        )}
      </div>
    </div>
  )
}
