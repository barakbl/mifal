import { HourglassIcon } from 'lucide-react'
import { StepTimePanel } from '@/features/review/StepTimePanel'
import { durationText, stepTimeLabel } from '@/features/review/stepTime'
import type { RunRecord } from '@/lib/api/types'

/** #1405: the limit of a long step ("2 h + 1 h, extension 1 of 2"), and its question while the agent keeps working. A run that
 * waits at "More time" shows the same panel in its review step instead. */
export function StepTimeBanner({ record }: { record: RunRecord }) {
  const number = record.issue?.number
  const live = record.status === 'running' || record.status === 'queued'
  const entry = Object.values(record.step_time ?? {}).find((t) => t.step_id && (t.ask != null || t.extra_s > 0) && record.steps.some((s) => s.id === t.step_id && s.status === 'running'))
  if (!live || !entry || number === undefined) return null
  const step = record.steps.find((s) => s.id === entry.step_id)
  const max = record.limits.agent_extensions
  const label = stepTimeLabel({ base_s: entry.base_s, extra_s: entry.extra_s, extensions: entry.extensions, max_extensions: max })
  return (
    <section className="space-y-3 rounded-xl border border-status-warn/30 bg-status-warn/10 p-4" data-testid="step-time-banner" aria-label="Step time">
      <h2 className="flex items-center gap-2 text-sm font-semibold">
        <HourglassIcon className="size-4" aria-hidden /> {step?.node_name ?? 'The step'} has {durationText(entry.base_s + entry.extra_s)} <span className="font-normal text-muted-foreground" data-testid="step-time-label">({label})</span>
      </h2>
      {entry.ask != null && (
        <>
          <p className="text-sm text-muted-foreground" data-testid="step-time-ask">
            It is near its limit and mifal could not tell whether it makes progress: {entry.ask.reason}. The agent keeps working until about {new Date(entry.ask.until).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}; with no answer the run waits.
          </p>
          <StepTimePanel number={number} ticket={record.ticket} seq={record.seq} stepId={entry.step_id} />
        </>
      )}
    </section>
  )
}
