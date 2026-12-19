import { ChevronDownIcon, Loader2Icon } from 'lucide-react'
import { jobModelLabel } from './JobParts'
import { useState } from 'react'
import type { JobStep, StudioJob, StudioJobPhase } from '@/lib/api/types'
import { elapsedMs, formatCost, formatDuration, useNow } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { useJobTrace } from './hooks'
import { STALE_MS, ago, usually } from './workingFormat'

const PHASE: Record<StudioJobPhase, string> = {
  starting: 'Starting',
  working: 'Working on the demo',
  screenshots: 'Taking screenshots',
  selfcheck: 'Self-check',
  done: 'Done',
  failed: 'Failed',
}

function counts(c: { edits: number; reads: number; commands: number }): string {
  const parts: string[] = []
  if (c.edits) parts.push(`${c.edits} ${c.edits === 1 ? 'edit' : 'edits'}`)
  if (c.reads) parts.push(`${c.reads} ${c.reads === 1 ? 'read' : 'reads'}`)
  if (c.commands) parts.push(`${c.commands} ${c.commands === 1 ? 'check' : 'checks'}`)
  return parts.join(', ')
}

function StepRow({ step, now }: { step: JobStep; now: number }) {
  const at = Date.parse(step.ts)
  return (
    <li className="flex items-baseline gap-2 py-0.5">
      <span className="min-w-0 flex-1 break-words">{step.label}{step.selfcheck && <span className="text-muted-foreground"> · self-check</span>}</span>
      {!Number.isNaN(at) && <span className="shrink-0 tabular-nums text-muted-foreground">{ago(now - at)}</span>}
    </li>
  )
}

/**
 * A running build / apply job (#663): its phase, ticking time, the last thing it did, a collapsed list of its steps
 * (tool and file names, read from the job's trace) and what it may cost. The page polls until it ends.
 */
/** "2 of 3 changes landed": how many of the changes an apply job was sent are marked applied in the version it made (#768). */
export function landedLine(job: StudioJob, pins: { applied_in?: string | null }[]): string | null {
  if (job.kind !== 'apply' || job.status === 'running' || !job.applying || !job.version) return null
  const landed = Math.min(job.applying, pins.filter((p) => p.applied_in === job.version).length)
  return `${landed} of ${job.applying} ${job.applying === 1 ? 'change' : 'changes'} landed`
}

export function Working({ job, what, number }: { job: StudioJob; what: string; number: number }) {
  const [open, setOpen] = useState(false)
  const phase = job.phase ?? 'working'
  const live = phase !== 'done' && phase !== 'failed'
  const now = useNow(live)
  const trace = useJobTrace(number, job.id, live)
  const steps = trace.data?.steps ?? []
  const latest = trace.data?.latest ?? null
  const c = trace.data?.counts
  const total = c ? c.edits + c.reads + c.commands + c.other : 0
  const elapsed = elapsedMs(job.started_at, null, now)
  const hint = usually(job.typical_s)
  const lastMs = job.last_activity_at ? elapsedMs(job.last_activity_at, null, now) : null
  const quietMs = lastMs ?? elapsedMs(job.phase_at ?? job.started_at, null, now)
  const stale = live && quietMs != null && quietMs > STALE_MS
  const title = job.kind === 'apply' && job.applying
    ? `Applying ${job.applying} ${job.applying === 1 ? 'change' : 'changes'}${job.version ? ` into ${job.version}` : ''}…`
    : what
  return (
    <div data-testid="design-working" className="flex min-w-0 flex-col gap-2 rounded-xl border bg-card p-3 text-sm">
      <p role="status" className="sr-only">{PHASE[phase]}{stale ? '. No recent activity.' : ''}</p>
      <div className="flex items-start gap-2.5">
        <Loader2Icon className="mt-0.5 size-4 shrink-0 animate-spin text-brand" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="break-words font-medium">{title}</p>
          <p data-testid="design-working-phase" className="break-words text-muted-foreground">
            {PHASE[phase]} · {formatDuration(elapsed != null ? Math.floor(elapsed / 1000) * 1000 : null)}{hint ? ` (${hint})` : ''}
          </p>
        </div>
      </div>
      <p data-testid="design-working-last" className="break-words text-xs text-muted-foreground">
        {lastMs != null ? `Last step ${ago(lastMs)}` : 'No step yet'}
        {' · '}job {job.id}{jobModelLabel(job) ? ` (${jobModelLabel(job)})` : ''}, {job.cost_usd > 0 ? `${formatCost(job.cost_usd)} so far, up to ${formatCost(job.cap_usd)}` : `up to ${formatCost(job.cap_usd)}`}
      </p>
      {stale && (
        <p data-testid="design-working-stale" className="rounded-lg bg-status-warn-text/10 px-2.5 py-1.5 text-xs text-status-warn-text">
          No activity for {Math.round((quietMs ?? 0) / 60_000)} min. The agent may be thinking: it stops at the cap or the time limit.
        </p>
      )}
      {trace.isError && <p data-testid="design-working-steps-unavailable" className="text-xs text-muted-foreground">Steps unavailable right now.</p>}
      {latest && c && (
        <div className="min-w-0 text-xs">
          <button
            type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} data-testid="design-working-steps-toggle"
            className="flex min-h-9 w-full min-w-0 items-center gap-1.5 rounded-md text-left outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-11"
          >
            <ChevronDownIcon className={cn('size-3.5 shrink-0 transition-transform', !open && '-rotate-90')} aria-hidden />
            <span className="min-w-0 flex-1 break-words"><span className="font-medium">{latest.label}</span> <span className="text-muted-foreground">({counts(c) || `${total} steps`})</span></span>
          </button>
          {open && (
            <ol data-testid="design-working-steps" className="mt-1 max-h-48 overflow-y-auto overscroll-contain rounded-lg border bg-muted/30 px-2.5 py-1.5">
              {[...steps].reverse().map((s) => <StepRow key={s.seq} step={s} now={now} />)}
            </ol>
          )}
        </div>
      )}
    </div>
  )
}
