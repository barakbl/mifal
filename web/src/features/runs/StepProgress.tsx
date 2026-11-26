import { elapsedMs } from '@/lib/format-run'
import { cn } from '@/lib/utils'

interface Props {
  startedAt: string | null
  now: number | null
  /** typical duration of this stage from earlier runs; null when there is no history */
  estimateMs: number | null
  /** the stage's name, used for the bar's accessible name */
  label?: string
}

/** Time-vs-estimate progress for a running stage. Without an estimate: an indeterminate bar and "Progress unknown". */
export function StepProgress({ startedAt, now, estimateMs, label = 'Run tests' }: Props) {
  const known = estimateMs != null && estimateMs > 0
  const elapsed = known ? (elapsedMs(startedAt, null, now ?? 0) ?? 0) : 0
  const over = known && elapsed >= estimateMs
  const pct = known ? Math.min(95, Math.round((elapsed / estimateMs) * 100)) : 0
  const text = !known ? 'Progress unknown' : over ? 'longer than usual' : `~${pct}%`
  return (
    <div className="flex items-center gap-2 pl-6" data-testid="step-progress">
      <div
        role="progressbar"
        aria-label={`${label} progress`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={known ? pct : undefined}
        aria-valuetext={text}
        className="relative h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-muted"
      >
        <span
          className={cn(
            'absolute inset-y-0 left-0 rounded-full bg-status-active transition-[width] duration-700 ease-linear motion-reduce:transition-none',
            !known && 'bg-status-active/25',
            (!known || over) && 'motion-safe:animate-pulse',
          )}
          style={{ width: known ? `${pct}%` : '100%' }}
        />
      </div>
      <span className="shrink-0 text-[10.5px] text-muted-foreground tabular-nums" title="Estimated from earlier runs">{text}</span>
    </div>
  )
}
