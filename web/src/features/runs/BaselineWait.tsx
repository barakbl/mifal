import { Hint } from '@/components/hint'
import type { WaitingOn } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { shortTime } from './StepProgress'

const num = (n: number) => n.toLocaleString('en-US')

/**
 * #472: a Run tests step whose own tests are done and that waits for the failed tests to run on main: what it checks, the
 * counts of that run, the time, or the slot queue. Wraps on a narrow screen; only the sha and counts keep their width.
 */
export function BaselineWait({ waiting, now }: { waiting: WaitingOn; now: number | null }) {
  const slot = waiting.ahead != null
  const total = waiting.total ?? 0
  const done = waiting.done ?? 0
  const counted = !slot && total > 0
  const since = Date.parse(waiting.since)
  const elapsed = now != null && Number.isFinite(since) ? Math.max(0, now - since) : null
  const pct = counted ? Math.min(100, Math.round((Math.min(done, total) / total) * 100)) : 0
  const text = slot
    ? `waiting for a test slot${waiting.ahead ? ` · ${waiting.ahead} ahead` : ''}`
    : counted
      ? `${num(done)} of ${num(total)} tests`
      : 'running'
  return (
    <div className="flex flex-col gap-1 pl-6" data-testid="baseline-wait">
      <div className="flex items-center gap-2">
        <div
          role="progressbar"
          aria-label="Checking the failures on main"
          aria-valuemin={0}
          aria-valuemax={counted ? total : 100}
          aria-valuenow={counted ? Math.min(done, total) : undefined}
          aria-valuetext={text}
          className="relative h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-muted"
        >
          <span
            className={cn('absolute inset-y-0 left-0 rounded-full bg-status-active transition-[width] duration-700 ease-linear motion-reduce:transition-none', !counted && 'bg-status-active/25 motion-safe:animate-pulse')}
            style={{ width: counted ? `${pct}%` : '100%' }}
          />
        </div>
      </div>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[10.5px] text-muted-foreground">
        <span className="font-medium">Checking the failures on main</span>
        {waiting.sha && <Hint text={waiting.sha}><code className="min-w-0 max-w-full truncate font-mono">{waiting.sha.slice(0, 7)}</code></Hint>}
        <span data-testid={slot ? 'baseline-wait-slot' : 'baseline-wait-counts'} className="tabular-nums">{text}</span>
        {elapsed != null && <span className="tabular-nums" data-testid="baseline-wait-time">{shortTime(elapsed)}</span>}
      </div>
    </div>
  )
}
