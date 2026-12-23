import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, CircleXIcon, LoaderCircleIcon, TriangleAlertIcon, UndoIcon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, qk } from '@/lib/api/client'
import type { DeployJob, DeployRelease, SandboxView } from '@/lib/api/types'
import { cn } from '@/lib/utils'

export const short = (sha: string) => sha.slice(0, 7)

export function Pill({ children, tone, testId }: { children: React.ReactNode; tone: 'ok' | 'muted' | 'warn' | 'fail'; testId?: string }) {
  return (
    <span
      data-testid={testId}
      className={cn(
        'shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset',
        tone === 'ok' ? 'bg-status-ok/10 text-status-ok-text ring-status-ok/25'
          : tone === 'warn' ? 'bg-status-warn/10 text-status-warn-text ring-status-warn/25'
            : tone === 'fail' ? 'bg-status-fail/10 text-status-fail-text ring-status-fail/25'
              : 'bg-muted text-muted-foreground ring-border',
      )}
    >
      {children}
    </span>
  )
}

/** `hideKinds`: warning kinds the page already says elsewhere, so the panel does not repeat them. */
export function ReleasePanel({ release, hideKinds = [] }: { release: DeployRelease; hideKinds?: string[] }) {
  const warnings = release.warnings.filter((w) => !hideKinds.includes(w.kind))
  return (
    <section data-testid="deploy-release" aria-label="What is in this release" className="space-y-3 rounded-xl border p-4">
      <h2 className="text-sm font-medium">In this release <code className="font-mono text-xs text-muted-foreground">{short(release.commit.sha)}</code></h2>
      {warnings.length ? (
        <ul data-testid="deploy-warnings" className="space-y-1.5">
          {warnings.map((w) => (
            <li key={w.kind + w.text} role="alert" data-kind={w.kind} className="flex items-start gap-2 rounded-lg border border-status-warn/30 bg-status-warn/10 p-2 text-sm text-status-warn-text">
              <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
              <span className="min-w-0 break-words">{w.text}</span>
            </li>
          ))}
        </ul>
      ) : null}
      <div>
        <h3 className="mb-1 text-xs font-medium text-muted-foreground">Tickets</h3>
        {release.tickets.length ? (
          <ul data-testid="deploy-tickets" className="space-y-1 text-sm">
            {release.tickets.map((t) => (
              <li key={t.number} className="break-words">
                <span className="font-medium">#{t.number}</span> {t.title}
                {t.umbrella ? <span className="text-muted-foreground"> (umbrella)</span> : null}
                {t.parent ? <span className="text-muted-foreground"> · part of #{t.parent}</span> : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No ticket is known for these commits: {release.commits.map((c) => c.subject).join('; ')}</p>
        )}
      </div>
      <div>
        <h3 className="mb-1 text-xs font-medium text-muted-foreground">Feature toggles <span className="font-normal">(current state in prod)</span></h3>
        {release.toggles_available ? (
          release.toggles.length ? (
            <ul data-testid="deploy-toggles" className="flex flex-wrap gap-1.5">
              {release.toggles.map((t) => (
                <li key={t.name} data-testid={`deploy-toggle-${t.name}`} className={cn('flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs', !t.in_release && 'opacity-60')}>
                  <span className="font-mono">{t.name}</span>
                  <span className={cn('font-medium', t.state === 'on' ? 'text-status-ok-text' : 'text-muted-foreground')}>{t.state === 'on' ? 'On' : t.state === 'off' ? 'Off' : 'Testers'}</span>
                  {t.in_release ? <span className="text-muted-foreground">· #{t.ticket}</span> : null}
                </li>
              ))}
            </ul>
          ) : <p className="text-sm text-muted-foreground">The service has no feature toggles.</p>
        ) : (
          <p data-testid="deploy-toggles-unavailable" className="text-sm text-muted-foreground">Toggle state unavailable.</p>
        )}
      </div>
    </section>
  )
}

export function JobPanel({ repo, job, sandboxes }: { repo: string; job: DeployJob; sandboxes?: SandboxView[] }) {
  const qc = useQueryClient()
  const [confirm, setConfirm] = useState('')
  const rollback = useMutation({
    mutationFn: () => api.deployRollback(repo, job.id, confirm),
    onSuccess: () => { toast.success(`Rolled back to ${job.rollback_to}`); setConfirm(''); void qc.invalidateQueries({ queryKey: qk.deploy(repo) }) },
    onError: (e: Error) => toast.error('The rollback failed', { description: e.message }),
  })
  const label = job.kind === 'verify' ? 'Verify' : 'Deploy'
  const holder = sandboxes?.find((s) => s.name === job.sandbox_name)?.held_by?.holder
  const failed = job.state === 'failed' || job.state === 'interrupted'
  return (
    <section data-testid="deploy-job" aria-label={`${label} ${short(job.sha)}`} className="space-y-3 rounded-xl border p-4">
      <h2 className="flex flex-wrap items-center gap-2 text-sm font-medium">
        {label} <code className="font-mono text-xs text-muted-foreground">{short(job.sha)}</code>
        <Pill tone={job.state === 'passed' ? 'ok' : job.state === 'running' ? 'muted' : 'warn'} testId="deploy-job-state">{job.state}</Pill>
      </h2>
      {job.state === 'running' ? (
        <p role="status" aria-live="polite" data-testid="deploy-job-running" className="flex min-w-0 items-center gap-2 text-sm">
          <LoaderCircleIcon className="size-4 shrink-0 motion-safe:animate-spin" aria-hidden />
          <span className="min-w-0 break-words">{job.phase === 'post_smoke' ? 'Deployed. Running the smoke tests against prod…' : job.phase === 'smoke' ? 'Running the smoke tests in the sandbox…' : job.phase === 'waiting' ? `Waiting for ${job.sandbox_name ? `sandbox ${job.sandbox_name}` : 'the sandbox'}: ${holder ?? 'another job'} is using it…` : job.kind === 'verify' ? `Starting the sandbox${job.sandbox_name ? ` ${job.sandbox_name}` : ''}…` : 'Deploying…'}</span>
        </p>
      ) : job.state === 'interrupted' ? (
        <p role="alert" className="text-sm text-status-fail-text">mifal restarted while this was running. Check prod before starting another deploy.</p>
      ) : (
        <p data-testid="deploy-job-summary" className={cn('flex items-start gap-1.5 break-words text-sm font-medium', job.state === 'passed' ? 'text-status-ok-text' : 'text-status-fail-text')}>
          {job.state === 'passed' ? <CircleCheckIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> : <CircleXIcon className="mt-0.5 size-4 shrink-0" aria-hidden />}
          {job.summary}
        </p>
      )}
      {job.smoke ? (
        <p data-testid="deploy-smoke" className={cn('text-sm', job.smoke_ok ? 'text-status-ok-text' : 'text-status-fail-text')}>
          Smoke tests: {job.smoke.summary.passed}/{job.smoke.summary.total} passed{job.smoke.summary.failed ? `, ${job.smoke.summary.failed} failed` : ''}
          {job.smoke.errors.map((e) => <span key={e} className="block break-words text-xs">{e}</span>)}
        </p>
      ) : null}
      {job.rollback_suggested && !job.rolled_back ? (
        <div role="alert" data-testid="deploy-rollback" className="space-y-2 rounded-lg border border-status-fail/30 bg-status-fail/10 p-3 text-sm">
          <p className="font-medium text-status-fail-text">The smoke tests failed after the deploy. Rolling back to <code className="font-mono">{job.rollback_to}</code> is suggested. Nothing was rolled back.</p>
          <div className="flex flex-wrap items-center gap-2">
            <Input
              aria-label={`Type ${job.rollback_to} to confirm the rollback`}
              placeholder={job.rollback_to ?? ''}
              value={confirm}
              onChange={(e) => { setConfirm(e.target.value); if (rollback.isError) rollback.reset() }}
              className="min-w-0 flex-1 font-mono max-md:h-11"
            />
            <Button type="button" variant="destructive" data-testid="deploy-rollback-go" disabled={confirm !== job.rollback_to || rollback.isPending} onClick={() => rollback.mutate()}>
              <UndoIcon className="size-4" aria-hidden />Roll back
            </Button>
          </div>
          {rollback.isError ? (
            <p data-testid="deploy-rollback-error" className="break-words text-xs font-medium text-status-fail-text">
              The rollback failed: {rollback.error.message}. Nothing was rolled back; your confirmation is kept, so you can try again.
            </p>
          ) : null}
        </div>
      ) : null}
      {job.rolled_back ? <p data-testid="deploy-rolled-back" className="text-sm text-status-ok-text">Rolled back to {job.rollback_to}.</p> : null}
      {job.log ? (
        <details open={failed} data-testid="deploy-log">
          <summary className="cursor-pointer text-xs font-medium text-muted-foreground max-md:flex max-md:items-center">{failed ? 'Failure log' : 'Log'}</summary>
          <pre className="mt-1 max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg border bg-muted/40 p-2 font-mono text-xs">{job.log}</pre>
        </details>
      ) : null}
    </section>
  )
}
