import { SparklesIcon } from 'lucide-react'
import type { Autonomy } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { AUTONOMY_LEVELS } from './lib'

/**
 * The 3-way autonomy control: a radio group of three buttons (stacked and 44 px tall at 360 px, in a row from `sm`).
 * `suggested` marks Haiku's level with a badge; `reason` is its one-line why.
 */
export function AutonomyPicker({ value, onChange, suggested = null, reason = '', disabled = false, label = 'Autonomy', testIdPrefix = 'autonomy', className }: {
  value: Autonomy
  onChange: (level: Autonomy) => void
  suggested?: Autonomy | null
  reason?: string
  disabled?: boolean
  label?: string
  testIdPrefix?: string
  className?: string
}) {
  const move = (dir: 1 | -1) => {
    const i = AUTONOMY_LEVELS.findIndex((l) => l.level === value)
    const next = AUTONOMY_LEVELS[(i + dir + AUTONOMY_LEVELS.length) % AUTONOMY_LEVELS.length]
    onChange(next.level)
  }
  return (
    <div className={cn('flex flex-col gap-2', className)} data-testid={`${testIdPrefix}-picker`}>
      <div role="radiogroup" aria-label={label} className="grid gap-2 sm:grid-cols-3">
        {AUTONOMY_LEVELS.map((l) => {
          const checked = value === l.level
          return (
            <button
              key={l.level}
              type="button"
              role="radio"
              aria-checked={checked}
              tabIndex={checked ? 0 : -1}
              disabled={disabled}
              data-testid={`${testIdPrefix}-${l.level}`}
              onClick={() => onChange(l.level)}
              onKeyDown={(e) => {
                if (e.key === 'ArrowRight' || e.key === 'ArrowDown') { e.preventDefault(); move(1) }
                else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') { e.preventDefault(); move(-1) }
              }}
              className={cn(
                'flex min-h-11 w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm ring-1 ring-inset outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60',
                checked ? 'bg-accent font-medium ring-2 ring-foreground' : 'bg-card ring-border hover:bg-muted',
              )}
            >
              <span aria-hidden className="grid size-5 shrink-0 place-items-center rounded-full bg-muted font-mono text-[11px] tabular-nums">{l.short}</span>
              <span className="min-w-0 flex-1 break-words">{l.label}</span>
              {suggested === l.level && (
                <span data-testid={`${testIdPrefix}-suggested`} className="inline-flex shrink-0 items-center gap-1 rounded-full bg-brand/10 px-1.5 py-0.5 text-[10px] font-medium text-brand">
                  <SparklesIcon className="size-3" aria-hidden />Haiku
                </span>
              )}
            </button>
          )
        })}
      </div>
      <p className="text-xs text-muted-foreground" data-testid={`${testIdPrefix}-help`}>
        {AUTONOMY_LEVELS.find((l) => l.level === value)?.help}
      </p>
      {reason && suggested != null && value === suggested && (
        <p className="text-xs text-muted-foreground" data-testid={`${testIdPrefix}-reason`}>Haiku suggests {suggested}: {reason}</p>
      )}
    </div>
  )
}
