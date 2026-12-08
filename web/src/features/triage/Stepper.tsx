import { cn } from '@/lib/utils'
import { STEP_LABEL, STEPS, type Step } from './lib'

/** The three steps as pills. Each has the full value in its accessible name: the visible text may wrap, never gets a bare "…". */
export function Stepper({ step, values, onPick }: { step: Step; values: Record<Step, string>; onPick: (s: Step) => void }) {
  return (
    <ol aria-label="Triage steps" data-testid="triage-stepper" className="grid grid-cols-3 gap-2">
      {STEPS.map((s, i) => (
        <li key={s} className="min-w-0">
          <button
            type="button"
            aria-current={step === s ? 'step' : undefined}
            aria-label={`${STEP_LABEL[s]}: ${values[s]}, step ${i + 1} of ${STEPS.length}`}
            title={values[s]}
            data-testid={`triage-step-${s}`}
            onClick={() => onPick(s)}
            className={cn(
              'flex min-h-11 w-full min-w-0 flex-col items-start rounded-lg px-3 py-1.5 text-left ring-1 ring-inset outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
              step === s ? 'bg-foreground text-background ring-foreground' : 'bg-card text-foreground ring-border hover:bg-muted',
            )}
          >
            <span aria-hidden className={cn('text-[11px] font-medium uppercase tracking-wide', step === s ? 'text-background/70' : 'text-muted-foreground')}>
              {i + 1}. {STEP_LABEL[s]}
            </span>
            <span aria-hidden className="line-clamp-2 w-full text-sm leading-tight font-medium break-words">{values[s]}</span>
          </button>
        </li>
      ))}
    </ol>
  )
}
