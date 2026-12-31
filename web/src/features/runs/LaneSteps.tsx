import { StatusIcon, STATUS_META } from '@/components/run-status'
import type { LaneStep } from '@/lib/api/types'
import { elapsedMs, formatCost, formatDuration, useNow } from '@/lib/format-run'
import { cn } from '@/lib/utils'

/** #1583: the steps the Coder builds one by one in the ticket of a lane (name, state, time, cost and the commit), under its row. */
export function LaneSteps({ steps }: { steps: LaneStep[] | undefined }) {
  const live = !!steps?.some((s) => s.status === 'running')
  const now = useNow(live)
  if (!steps || steps.length === 0) return null
  return (
    <ol data-testid="lane-steps" aria-label="Steps of the lane" className="mt-1.5 space-y-1 border-l-2 border-border pl-2.5">
      {steps.map((s) => {
        const ms = s.status === 'running' ? elapsedMs(s.started_at, null, now) : s.duration_ms
        const hasTime = ms != null && (s.status !== 'pending')
        return (
          <li
            key={s.n}
            data-testid="lane-step"
            data-status={s.status}
            className={cn('flex flex-wrap items-start gap-x-3 gap-y-0.5 rounded-md border bg-card/60 px-2.5 py-1.5', s.status === 'pending' && 'border-dashed text-muted-foreground', s.status === 'failed' && 'border-status-fail/40')}
          >
            <span className="flex min-w-0 flex-1 basis-48 items-start gap-2">
              <StatusIcon status={s.status} className="mt-0.5 size-4" />
              <span className="sr-only">{STATUS_META[s.status].label}</span>
              <span className="line-clamp-2 min-w-0 break-words text-sm font-medium">{s.n}. {s.title}</span>
            </span>
            <span className="flex shrink-0 items-center gap-3 pl-6 font-mono text-xs text-muted-foreground tabular-nums sm:pl-0">
              {s.commit && <span data-testid="lane-step-commit">{s.commit.slice(0, 7)}</span>}
              {hasTime && <span data-testid="lane-step-time">{formatDuration(ms)}</span>}
              {s.cost_usd > 0 && <span data-testid="lane-step-cost">{formatCost(s.cost_usd)}</span>}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
