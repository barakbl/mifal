import { cn } from '@/lib/utils'
import type { Idea, IdeaMaturity } from '@/lib/api/types'
import { MATURITIES } from '../lib'

/** The five maturities as one segmented control: the current one is filled, a click on another changes it. In work goes
 *  through Move to Triage (the caller decides), so it never changes by itself. */
export function MaturityStepper({ idea, onPick, disabled }: { idea: Idea; onPick: (to: IdeaMaturity) => void; disabled?: boolean }) {
  return (
    <div role="radiogroup" aria-label="Maturity" data-testid="maturity-stepper" className="inline-flex max-w-full overflow-x-auto rounded-full border bg-muted/40 p-0.5">
      {MATURITIES.map((m) => {
        const on = idea.maturity === m.id
        return (
          <button
            key={m.id}
            type="button"
            role="radio"
            aria-checked={on}
            disabled={disabled}
            data-testid={`stepper-${m.id}`}
            onClick={() => { if (!on) onPick(m.id) }}
            className={cn(
              'inline-flex h-8 shrink-0 items-center rounded-full px-3 text-sm outline-offset-2 max-md:h-11 max-md:px-3.5',
              on ? 'bg-foreground font-medium text-background' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {m.label}
          </button>
        )
      })}
    </div>
  )
}
