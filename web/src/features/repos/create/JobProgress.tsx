import { useEffect, useRef } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { AlertTriangleIcon, CheckIcon, ChevronRightIcon, CopyIcon, LoaderCircleIcon, RefreshCwIcon, XIcon } from 'lucide-react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { RepoJobStep, RepoJob } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { folderName, scrubHome } from './lib'
import { useRepoJob } from './useRepoJob'

function StepDot({ status }: { status: RepoJobStep['status'] }) {
  const base = 'mt-0.5 grid size-5 shrink-0 place-items-center rounded-full border'
  if (status === 'done') return <span aria-hidden className={cn(base, 'border-status-ok bg-status-ok/15 text-status-ok-text')}><CheckIcon className="size-3" /></span>
  if (status === 'failed') return <span aria-hidden className={cn(base, 'border-status-fail bg-status-fail/15 text-status-fail-text')}><XIcon className="size-3" /></span>
  if (status === 'running') return <span aria-hidden className={cn(base, 'border-brand text-brand')}><LoaderCircleIcon className="size-3 animate-spin" /></span>
  return <span aria-hidden className={cn(base, 'border-dashed text-muted-foreground')} />
}

const STATUS_WORD: Record<RepoJobStep['status'], string> = { pending: 'waiting', running: 'running', done: 'done', failed: 'failed' }

function title(job: RepoJob): string {
  if (job.state === 'done') return job.kind === 'clone' ? 'Cloned and added' : `${job.name} is ready`
  if (job.kind === 'clone') return `Cloning ${job.name}`
  return `Setting up ${job.name}`
}

export interface JobProgressProps {
  path: string
  /** the dialog was reopened on a job that was already going */
  resumed?: boolean
  /** a link inside was followed (closes the dialog) */
  onNavigate: () => void
  /** the job finished and the repo is added; Kickoff hooks in here */
  onDone?: (repoId: string) => void
  pollMs?: number
}

export function JobProgress({ path, resumed, onNavigate, onDone, pollMs }: JobProgressProps) {
  const qc = useQueryClient()
  const q = useRepoJob(path, pollMs)
  const job = q.data
  const retry = useMutation({
    mutationFn: () => api.retryRepoJob(path),
    onSuccess: (j) => qc.setQueryData(qk.repoJob(path), j),
    onError: () => toast.error('Couldn’t retry. Try again in a moment.'),
  })

  const doneFor = useRef<string | null>(null)
  useEffect(() => {
    if (job?.state === 'done' && job.repo_id && doneFor.current !== job.repo_id) {
      doneFor.current = job.repo_id
      void qc.invalidateQueries({ queryKey: qk.repos })
      onDone?.(job.repo_id)
    }
  }, [job, qc, onDone])

  if (q.isPending) {
    return (
      <div role="status" data-testid="job-loading" className="grid grid-cols-1 gap-3">
        <span className="sr-only">Reading the job…</span>
        <Skeleton className="h-5 w-1/2" />{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-8 w-full" />)}
      </div>
    )
  }
  if (q.isError || !job) {
    return <p role="alert" data-testid="job-missing" className="text-sm text-muted-foreground">{q.isError ? 'Couldn’t read the job. Close this and open the folder again.' : 'There is no job for this folder.'}</p>
  }

  const failed = job.steps.find((s) => s.status === 'failed')
  const resumeFrom = job.steps.find((s) => s.status !== 'done')
  const copyError = async (text: string) => {
    try { await navigator.clipboard.writeText(text); toast.success('Copied') } catch { toast.error('Couldn’t copy. Select the text and copy it by hand.') }
  }

  return (
    <div data-testid="job-progress" data-state={job.state} className="grid grid-cols-1 gap-4">
      <div className="min-w-0">
        <h3 className="text-sm font-semibold">{title(job)}</h3>
        <p className="truncate font-mono text-xs text-muted-foreground">{job.display}</p>
      </div>

      {failed && (
        <div role="alert" data-testid="job-failed" className="flex items-start gap-2 rounded-lg border border-status-warn/40 bg-status-warn/10 p-3 text-sm">
          <AlertTriangleIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-status-warn-text" />
          <p><b>{failed.label} failed.</b> Nothing was deleted{job.owner ? <>: {job.owner}/{job.name} on GitHub and the local commit are kept</> : null}.</p>
        </div>
      )}
      {resumed && !failed && job.state === 'running' && (
        <div role="status" data-testid="job-resumed" className="flex items-start gap-2 rounded-lg border bg-muted/40 p-3 text-sm">
          <RefreshCwIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-brand" />
          <p><b>Picked up where it stopped.</b> This job for <span className="font-mono text-[13px] [overflow-wrap:anywhere]">{job.display}</span> was already going; it carries on from {resumeFrom?.label ?? 'the last step'}.</p>
        </div>
      )}

      <ol aria-live="polite" data-testid="job-steps" className="grid grid-cols-1 gap-3">
        {job.steps.map((s) => (
          <li key={s.key} data-testid={`step-${s.key}`} data-status={s.status} className="grid grid-cols-[auto_1fr_auto] gap-x-3 gap-y-0.5">
            <StepDot status={s.status} />
            <span className={cn('text-sm font-medium', s.status === 'pending' && 'text-muted-foreground')}>
              {s.label}<span className="sr-only"> · {STATUS_WORD[s.status]}</span>
            </span>
            <span className="text-xs text-muted-foreground">{s.status === 'done' && s.seconds !== null ? `${s.seconds.toFixed(1)} s` : s.status === 'running' ? 'running' : ''}</span>
            <span />
            <span className="col-span-2 min-w-0 text-xs text-muted-foreground [overflow-wrap:anywhere]">{s.detail}</span>
            {s.status === 'failed' && (
              <div className="col-span-3 mt-2 grid grid-cols-1 gap-2 rounded-lg border border-status-fail/30 bg-status-fail/8 p-3">
                <pre data-testid="step-error" className="max-h-40 overflow-auto font-mono text-xs whitespace-pre-wrap [overflow-wrap:anywhere]">{scrubHome(s.error ?? 'It failed without a message.')}</pre>
                {s.next && <p className="text-xs text-muted-foreground">{scrubHome(s.next)}</p>}
                <div className="flex flex-wrap gap-2">
                  <Button type="button" size="sm" data-testid="retry-btn" disabled={retry.isPending} onClick={() => retry.mutate()} className="max-md:h-11">
                    {retry.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <RefreshCwIcon aria-hidden />}
                    Retry from here
                  </Button>
                  <Button type="button" variant="outline" size="sm" onClick={() => void copyError(scrubHome(s.error ?? ''))} className="max-md:h-11"><CopyIcon aria-hidden />Copy error</Button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ol>

      {job.state === 'done' && job.repo_id ? (
        <div data-testid="done-card" className="grid grid-cols-1 gap-2 rounded-lg border bg-card p-3">
          <h3 className="flex items-center gap-2 text-sm font-semibold"><CheckIcon aria-hidden className="size-4 text-status-ok-text" />Added to mifal as ‘{job.repo_id}’</h3>
          <p className="font-mono text-xs [overflow-wrap:anywhere]">{job.display}</p>
          <div>
            <Button render={<Link to={repoPath(job.repo_id)} onClick={onNavigate} data-testid="open-repo" />} nativeButton={false} className="max-md:h-11">
              Open {folderName(job.name)}<ChevronRightIcon aria-hidden />
            </Button>
          </div>
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">You can close this. The job is kept per folder: open {folderName(job.display)} again to see it or carry on.</p>
      )}
    </div>
  )
}
