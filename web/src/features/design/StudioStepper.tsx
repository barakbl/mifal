// The step bar of the studio shell: not started, current, done, and what is still missing in a step (a count).
// Not a wizard: a done step can be opened again at any time; a step not started says what unlocks it.
import { useEffect, useRef, useState } from 'react'
import { CheckIcon, FlagIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { NextAction, StepId, StepInfo } from './studioSteps'

function StepDot({ step, n }: { step: StepInfo; n: number }) {
  return (
    <span
      aria-hidden
      className={cn(
        'grid size-6 shrink-0 place-items-center rounded-full border text-xs font-semibold',
        step.state === 'done' && 'border-transparent bg-foreground text-background',
        step.state === 'current' && 'border-transparent bg-brand text-brand-foreground',
        step.state === 'not-started' && 'text-muted-foreground',
      )}
    >
      {step.state === 'done' ? <CheckIcon className="size-3.5" /> : step.id === 'finish' && step.state !== 'current' ? <FlagIcon className="size-3" /> : n}
    </span>
  )
}

const STATE_WORD: Record<StepInfo['state'], string> = { 'not-started': 'not started', current: 'current', done: 'done' }

export function StudioStepper({ steps, shown, next, onSelect, onFinish }: {
  steps: StepInfo[]; shown: StepId; next: NextAction; onSelect: (id: StepId) => void; onFinish?: () => void
}) {
  const [why, setWhy] = useState<string | null>(null)
  const strip = useRef<HTMLOListElement>(null)
  // on a phone the bar scrolls inside itself: keep the shown step in view
  useEffect(() => {
    const ol = strip.current
    const el = ol?.querySelector<HTMLElement>('[aria-current="step"]')?.parentElement
    if (ol && el && ol.scrollWidth > ol.clientWidth) ol.scrollLeft = Math.max(0, el.offsetLeft - ol.clientWidth / 2 + el.offsetWidth / 2)
  }, [shown])
  const at = Math.max(0, steps.findIndex((s) => s.id === shown))
  const current = steps.find((s) => s.state === 'current')
  const nextStep = steps.find((s) => s.id === next.step)
  const elsewhere = current !== undefined && current.id !== shown
  return (
    <section aria-label="Design steps" data-testid="studio-stepper" data-tour="steps" className="rounded-xl border bg-card">
      <p className="px-3.5 pt-3 text-xs font-medium uppercase tracking-wide text-muted-foreground md:hidden" data-testid="step-counter">
        Step {at + 1} of {steps.length} · {steps[at].title}
      </p>
      <nav aria-label="Steps">
        <ol ref={strip} className="relative flex gap-1.5 overflow-x-auto p-2.5 md:gap-2">
          {steps.map((s, n) => {
            const locked = s.locked !== null
            return (
              <li key={s.id} className="shrink-0 md:min-w-0 md:flex-1">
                <button
                  type="button" data-testid={`step-${s.id}`} data-state={s.state} data-missing={s.missing}
                  aria-current={s.id === shown ? 'step' : undefined} aria-disabled={locked || undefined}
                  onClick={() => { if (locked) { setWhy(s.locked) } else { setWhy(null); onSelect(s.id) } }}
                  className={cn(
                    'flex min-h-11 w-full items-center gap-2 rounded-lg border px-2.5 py-1.5 text-left text-sm outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                    s.id === shown ? 'border-brand bg-brand/8' : 'border-transparent hover:bg-muted/60',
                    locked && 'cursor-not-allowed opacity-70 hover:bg-transparent',
                  )}
                >
                  <StepDot step={s} n={n + 1} />
                  <span className="min-w-0">
                    <span className={cn('block truncate font-medium', s.state === 'current' && 'text-brand')}>
                      {s.title}<span className="sr-only"> ({STATE_WORD[s.state]}{s.missing > 0 ? `, ${s.missing} missing` : ''})</span>
                    </span>
                    <span className="block truncate text-xs text-muted-foreground max-md:hidden">
                      {locked ? s.locked : s.state === 'done' ? (s.missing > 0 ? `Done · ${s.missing} missing` : 'Done') : s.blurb}
                    </span>
                  </span>
                  {s.missing > 0 && (
                    <span
                      data-testid={`step-missing-${s.id}`} aria-hidden
                      className="ml-auto grid min-w-5 shrink-0 place-items-center rounded-full bg-status-warn/25 px-1.5 text-xs font-semibold tabular-nums text-status-warn-text"
                    >
                      {s.missing}
                    </span>
                  )}
                </button>
              </li>
            )
          })}
        </ol>
      </nav>
      <p role="status" data-testid="step-why" hidden={why === null} className="px-3.5 pb-2.5 text-sm text-muted-foreground">{why}</p>
      <div data-testid="next-action" data-tour="next" className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-b-xl border-t bg-brand/8 px-3.5 py-3">
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold uppercase tracking-wide text-brand">Next</p>
          <p className="font-medium" data-testid="next-title">{next.title}</p>
          <p className="text-sm text-muted-foreground">{next.hint}</p>
        </div>
        {next.step === 'finish' ? (
          onFinish
            ? <Button className="max-md:h-11 max-md:w-full" data-testid="next-go" onClick={onFinish}><FlagIcon /> Finish design</Button>
            : <p data-testid="next-blocked" className="text-sm text-muted-foreground">Finish is not ready yet: the server still lists blockers under the Finish button.</p>
        ) : elsewhere && nextStep ? (
          <Button className="max-md:h-11 max-md:w-full" data-testid="next-go" onClick={() => onSelect(next.step)}>Go to {nextStep.title}</Button>
        ) : null}
      </div>
    </section>
  )
}
