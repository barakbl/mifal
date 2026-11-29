import type { ToggleState } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { STATES } from './lib'

const ACTIVE: Record<ToggleState, string> = {
  off: 'bg-muted-foreground/15 text-foreground',
  testers: 'bg-amber-500/20 text-amber-800 dark:text-amber-200',
  on: 'bg-emerald-500/20 text-emerald-800 dark:text-emerald-200',
}

/** Off / Testers / On switch (a radio group); `states` narrows it (mifal's own toggles have no testers). */
export function StateSwitch({ id, label, value, disabled, className, states, onChange }: {
  id: string; label: string; value: ToggleState; disabled?: boolean; className?: string
  /** the states offered (default: all three) */
  states?: ToggleState[]
  onChange: (s: ToggleState) => void
}) {
  return (
    <div
      role="radiogroup" aria-label={`${label} state`} data-testid={`toggle-switch-${id}`} data-value={value}
      className={cn('inline-flex rounded-lg border bg-background p-0.5', className)}
    >
      {STATES.filter((s) => !states || states.includes(s.value)).map((s) => {
        const checked = s.value === value
        return (
          <button
            key={s.value} type="button" role="radio" aria-checked={checked} disabled={disabled}
            data-testid={`toggle-state-${id}-${s.value}`} onClick={() => !checked && onChange(s.value)}
            className={cn(
              'min-w-14 rounded-md px-2.5 py-1 text-xs font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-60 max-md:min-h-11 max-md:min-w-16 max-md:flex-1',
              checked ? ACTIVE[s.value] : 'text-muted-foreground hover:bg-muted hover:text-foreground',
            )}
          >
            {s.label}
          </button>
        )
      })}
    </div>
  )
}
