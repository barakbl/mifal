// Parts of a studio job that the canvas and the Refine step both show: the failed job and the list of jobs with their costs.
import { CircleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { StudioJob } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'

/** "Opus 5.5 · high": the job's model (friendly name) and the effort it ran at, when one was set. */
export function jobModelLabel(job: Pick<StudioJob, 'model' | 'effort'>): string {
  const m = /^claude-(opus|sonnet|haiku|fable)-(\d+)-(\d+)$/.exec(job.model ?? '')
  const name = m ? `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}.${m[3]}` : (job.model ?? '')
  return [name, job.effort].filter(Boolean).join(' · ')
}

export function Failed({ job, onRetry, retrying, retryLabel }: { job: StudioJob; onRetry: () => void; retrying: boolean; retryLabel: string }) {
  return (
    <div role="alert" data-testid="design-job-failed" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-fail-text/30 p-3 text-sm text-status-fail-text">
      <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">Job {job.id} ({job.kind}) failed{job.error ? `: ${job.error}` : ''}. It cost {formatCost(job.cost_usd)}.</span>
      <Button variant="outline" size="sm" className="max-md:h-11" disabled={retrying} onClick={onRetry} data-testid="design-job-retry">{retryLabel}</Button>
    </div>
  )
}

export function JobsList({ jobs }: { jobs: StudioJob[] }) {
  const mine = jobs.filter((j) => j.option)
  if (mine.length === 0) return null
  return (
    <details data-testid="design-jobs" className="rounded-xl border bg-card p-3 text-sm">
      <summary className="cursor-pointer font-medium max-md:py-2">Jobs and costs ({mine.length})</summary>
      <ul className="mt-2 space-y-1">
        {mine.map((j) => (
          <li key={j.id} data-testid={`job-${j.id}`} className="flex flex-wrap items-center gap-x-3 text-xs">
            <span className="font-mono">{j.id}</span>
            <span>{j.kind}{j.version ? ` → ${j.version}` : ''}</span>
            {jobModelLabel(j) && <span data-testid={`job-${j.id}-model`} className="text-muted-foreground">{jobModelLabel(j)}</span>}
            <span className={j.status === 'failed' ? 'text-status-fail-text' : 'text-muted-foreground'}>{j.status}</span>
            <span className="ml-auto tabular-nums">{j.status === 'running' ? `up to ${formatCost(j.cap_usd)}` : formatCost(j.cost_usd)}</span>
          </li>
        ))}
      </ul>
    </details>
  )
}
