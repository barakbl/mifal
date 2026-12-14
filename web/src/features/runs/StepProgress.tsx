import { Hint } from '@/components/hint'
import { elapsedMs } from '@/lib/format-run'
import type { StepProgressData } from '@/lib/api/types'
import { cn } from '@/lib/utils'

interface Props {
  startedAt: string | null
  now: number | null
  /** typical duration of this stage from earlier runs; null when there is no history */
  estimateMs: number | null
  /** the stage's name, used for the bar's accessible name */
  label?: string
  /** #303: the live state from the test runner (counts, slot queue); absent = only the time bar */
  progress?: StepProgressData | null
  /** a single line for a board card */
  compact?: boolean
}

/** No test finished for this long: an amber hint (nothing is killed) */
export const STALL_MS = 10 * 60_000
const FAILURES_SHOWN = 3

const num = (n: number) => n.toLocaleString('en-US')

/** "45s", "4m", "1h 5m": coarse on purpose, it is an estimate */
export function shortTime(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000))
  if (s < 60) return `${s}s`
  const m = Math.round(s / 60)
  return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${m % 60}m`
}

/** "45s", "3m 12s", "1h 5m": the elapsed time of a card line */
function clock(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  return m < 60 ? `${m}m ${s % 60}s` : `${Math.floor(m / 60)}h ${m % 60}m`
}

function stalled(p: StepProgressData | null | undefined, now: number | null): number | null {
  if (!p || p.state !== 'running' || !p.has_counts || now == null || !p.last_move_at) return null
  const since = now - Date.parse(p.last_move_at)
  return Number.isFinite(since) && since >= STALL_MS ? since : null
}

/** "812 / 2,314 · 1 failed", "812 done · 1 failed" without a total */
export function countsText(p: StepProgressData): string {
  const head = p.total != null && p.total > 0 ? `${num(p.done)} / ${num(p.total)}` : `${num(p.done)} done`
  return p.failed > 0 ? `${head} · ${num(p.failed)} failed` : head
}

/**
 * Progress of a running stage. With the runner's counts: a bar of tests done, "812 / 2,314 · 1 failed", the phase, the
 * time beside it ("4m of about 9m"), the first failed names and an amber hint when nothing moves. While it waits for a
 * check slot: that, and how many are ahead. Without counts: time against the usual duration, as before (#94), counted
 * from when the slot was taken.
 */
export function StepProgress({ startedAt, now, estimateMs, label = 'Run tests', progress, compact = false }: Props) {
  const waiting = progress?.state === 'waiting'
  const counts = !waiting && progress?.has_counts ? progress : null
  const start = progress?.running_since ?? startedAt
  const elapsed = elapsedMs(start, null, now ?? 0) ?? 0
  const known = estimateMs != null && estimateMs > 0
  const quiet = stalled(progress, now)

  let text: string
  let valueNow: number | undefined
  let valueMax = 100
  let valueText: string
  let pct = 0
  let faint = false // an indeterminate bar: no value to show
  let pulse = false
  if (waiting) {
    text = progress!.ahead ? `Waiting for a check slot · ${progress!.ahead} ahead` : 'Waiting for a check slot'
    valueText = text
    faint = pulse = true
  } else if (counts) {
    text = countsText(counts)
    valueText = counts.total ? `${num(counts.done)} of ${num(counts.total)}${counts.failed ? `, ${num(counts.failed)} failed` : ''}` : text
    if (counts.total != null && counts.total > 0) {
      valueNow = Math.min(counts.done, counts.total)
      valueMax = counts.total
      pct = Math.min(100, Math.round((valueNow / counts.total) * 100))
    } else faint = pulse = true
  } else {
    const over = known && elapsed >= estimateMs
    pct = known ? Math.min(95, Math.round((elapsed / estimateMs) * 100)) : 0
    text = !known ? 'Progress unknown' : over ? 'longer than usual' : `~${pct}%`
    // #801: a card with no counts (a runner mifal cannot read) says how long the step has run, not "Progress unknown"
    if (compact && progress) text = `${label} · ${clock(elapsed)}${known ? ` of ~${shortTime(estimateMs)}` : ''}`
    valueText = text
    valueNow = known ? pct : undefined
    faint = !known
    pulse = !known || over
  }
  const timeText = counts
    ? known ? `${shortTime(elapsed)} of about ${shortTime(estimateMs)}` : shortTime(elapsed)
    : null
  const failing = !!counts && counts.failed > 0
  const bar = (
    <div
      role="progressbar"
      aria-label={`${label} progress`}
      aria-valuemin={0}
      aria-valuemax={valueMax}
      aria-valuenow={valueNow}
      aria-valuetext={valueText}
      className={cn('relative min-w-0 flex-1 overflow-hidden rounded-full bg-muted', compact ? 'h-1' : 'h-1.5')}
    >
      <span
        className={cn(
          'absolute inset-y-0 left-0 rounded-full transition-[width] duration-700 ease-linear motion-reduce:transition-none',
          failing ? 'bg-status-fail' : 'bg-status-active',
          faint && 'bg-status-active/25',
          pulse && 'motion-safe:animate-pulse',
        )}
        style={{ width: faint ? '100%' : `${pct}%` }}
      />
    </div>
  )
  const failures = counts?.failures ?? []
  const stallText = quiet != null ? `Stalled: no test finished for ${Math.floor(quiet / 60_000)} min${progress?.current ? ` (${progress.current})` : ''}` : null

  if (compact) {
    return (
      <div className="flex flex-col gap-1" data-testid="step-progress">
        <div className="flex items-center gap-2">
          {bar}
          <span className={cn('shrink-0 text-[10.5px] tabular-nums', waiting ? 'text-muted-foreground' : failing ? 'text-status-fail-text' : 'text-muted-foreground')}>{text}</span>
        </div>
        {stallText && <span role="status" data-testid="progress-stalled" className="text-[11px] text-status-warn-text">{stallText}</span>}
        {failures[0] && (
          <span role="status" data-testid="progress-failures-compact" className="min-w-0 truncate font-mono text-[10.5px] text-status-fail-text" title={failures[0]}>
            {failures[0]}{counts && counts.failed > 1 ? <span className="font-sans text-muted-foreground"> +{num(counts.failed - 1)} more</span> : null}
          </span>
        )}
      </div>
    )
  }

  const shown = failures.slice(0, FAILURES_SHOWN)
  return (
    <div className="flex flex-col gap-1 pl-6" data-testid="step-progress">
      <div className="flex items-center gap-2">
        {bar}
        <Hint text={counts ? undefined : waiting ? 'Another check holds the slots' : 'Estimated from earlier runs'}><span
          className={cn('shrink-0 text-[10.5px] tabular-nums', failing ? 'font-medium text-status-fail-text' : 'text-muted-foreground')}
          data-testid={waiting ? 'progress-waiting' : undefined}
        >
          {text}
        </span></Hint>
      </div>
      {counts && (
        <div className="flex min-w-0 items-baseline gap-x-2 text-[10.5px] text-muted-foreground">
          {counts.phase && <span className="shrink-0 font-medium">{counts.phase}</span>}
          {timeText && <Hint text={"Time since the step got a check slot, and the usual time from earlier runs"}><span className="shrink-0 tabular-nums">{timeText}</span></Hint>}
          {counts.current && <Hint text={counts.current} className="min-w-0 flex-1"><span className="min-w-0 flex-1 truncate font-mono">{counts.current}</span></Hint>}
        </div>
      )}
      {stallText && <span role="status" data-testid="progress-stalled" className="text-[11px] font-medium text-status-warn-text">{stallText}</span>}
      {shown.length > 0 && (
        <div role="status" aria-live="polite"><ul data-testid="progress-failures" className="space-y-0.5" aria-label="Failed tests so far">
          {shown.map((f) => (
            <li key={f} className="truncate font-mono text-[10.5px] text-status-fail-text"><Hint text={f}>{f}</Hint></li>
          ))}
          {counts && counts.failed > shown.length && (
            <li className="text-[10.5px] text-muted-foreground"><Hint text={failures.slice(FAILURES_SHOWN).join('\n') || undefined}>+{num(counts.failed - shown.length)} more</Hint></li>
          )}
        </ul></div>
      )}
    </div>
  )
}
