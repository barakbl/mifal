import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, CircleXIcon, LoaderCircleIcon, RefreshCwIcon, RocketIcon, ShieldCheckIcon, TriangleAlertIcon, UndoIcon } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { SiteHeader } from '@/components/site-header'
import { TAB_BAR_PAD } from '@/components/mobile-tab-bar'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { usePageTitle } from '@/hooks/use-page-title'
import { api, qk } from '@/lib/api/client'
import type { DeployCommit, DeployJob, DeployManagerView, DeployRelease } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

const short = (sha: string) => sha.slice(0, 7)

function Pill({ children, tone, testId }: { children: React.ReactNode; tone: 'ok' | 'muted' | 'warn'; testId?: string }) {
  return (
    <span
      data-testid={testId}
      className={cn(
        'shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset',
        tone === 'ok' ? 'bg-status-ok/10 text-status-ok-text ring-status-ok/25'
          : tone === 'warn' ? 'bg-status-warn/10 text-status-warn-text ring-status-warn/25'
            : 'bg-muted text-muted-foreground ring-border',
      )}
    >
      {children}
    </span>
  )
}

function CommitList({ commits, selected, locked, onPick }: { commits: DeployCommit[]; selected: string | null; locked: boolean; onPick: (sha: string) => void }) {
  if (commits.length === 0) {
    return <p data-testid="deploy-empty" className="rounded-xl border p-4 text-sm text-muted-foreground">No commits on the default branch yet.</p>
  }
  return (
    <div role="radiogroup" aria-label="Commits merged to the default branch, newest first" className="divide-y overflow-hidden rounded-xl border">
      {commits.map((c) => {
        const on = c.sha === selected
        return (
          <label
            key={c.sha}
            data-testid={`deploy-commit-${short(c.sha)}`}
            className={cn('flex cursor-pointer items-start gap-3 p-3 sm:px-4', on && 'bg-muted/60', locked && !on && 'cursor-not-allowed opacity-60', 'max-md:min-h-11')}
          >
            <input type="radio" name="deploy-commit" className="mt-1 size-4 shrink-0" checked={on} disabled={locked} onChange={() => onPick(c.sha)} aria-label={`${short(c.sha)} ${c.subject}`} />
            <span className="min-w-0 flex-1 space-y-1">
              <span className="block break-words text-sm font-medium">{c.subject}</span>
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                <code className="font-mono">{short(c.sha)}</code>
                {c.ticket ? <span>#{c.ticket}</span> : null}
                {c.at ? <span>{formatRelative(c.at)}</span> : null}
                {c.in_prod ? <Pill tone="ok" testId="deploy-in-prod">In prod</Pill> : null}
                {c.verified ? <Pill tone="ok" testId="deploy-verified">Verified</Pill> : null}
              </span>
            </span>
          </label>
        )
      })}
    </div>
  )
}

function ReleasePanel({ release }: { release: DeployRelease }) {
  return (
    <section data-testid="deploy-release" aria-label="What is in this release" className="space-y-3 rounded-xl border p-4">
      <h2 className="text-sm font-medium">In this release <code className="font-mono text-xs text-muted-foreground">{short(release.commit.sha)}</code></h2>
      {release.warnings.length ? (
        <ul data-testid="deploy-warnings" className="space-y-1.5">
          {release.warnings.map((w) => (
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

function JobPanel({ repo, job }: { repo: string; job: DeployJob }) {
  const qc = useQueryClient()
  const [confirm, setConfirm] = useState('')
  const rollback = useMutation({
    mutationFn: () => api.deployRollback(repo, job.id, confirm),
    onSuccess: () => { toast.success(`Rolled back to ${job.rollback_to}`); setConfirm(''); void qc.invalidateQueries({ queryKey: qk.deploy(repo) }) },
    onError: (e: Error) => toast.error('The rollback failed', { description: e.message }),
  })
  const label = job.kind === 'verify' ? 'Verify' : 'Deploy'
  const failed = job.state === 'failed' || job.state === 'interrupted'
  return (
    <section data-testid="deploy-job" aria-label={`${label} ${short(job.sha)}`} className="space-y-3 rounded-xl border p-4">
      <h2 className="flex flex-wrap items-center gap-2 text-sm font-medium">
        {label} <code className="font-mono text-xs text-muted-foreground">{short(job.sha)}</code>
        <Pill tone={job.state === 'passed' ? 'ok' : job.state === 'running' ? 'muted' : 'warn'} testId="deploy-job-state">{job.state}</Pill>
      </h2>
      {job.state === 'running' ? (
        <p role="status" aria-live="polite" data-testid="deploy-job-running" className="flex items-center gap-2 text-sm">
          <LoaderCircleIcon className="size-4 shrink-0 motion-safe:animate-spin" aria-hidden />
          {job.phase === 'post_smoke' ? 'Deployed. Running the smoke tests against prod…' : job.phase === 'smoke' ? 'Running the smoke tests in the sandbox…' : job.kind === 'verify' ? 'Starting the sandbox…' : 'Deploying…'}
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
            <input
              aria-label={`Type ${job.rollback_to} to confirm the rollback`}
              placeholder={job.rollback_to ?? ''}
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              className="h-9 min-w-0 flex-1 rounded-lg border bg-background px-3 font-mono text-sm max-md:min-h-11"
            />
            <Button type="button" variant="destructive" data-testid="deploy-rollback-go" disabled={confirm !== job.rollback_to || rollback.isPending} onClick={() => rollback.mutate()} className="max-md:min-h-11">
              <UndoIcon className="size-4" aria-hidden />Roll back
            </Button>
          </div>
        </div>
      ) : null}
      {job.rolled_back ? <p data-testid="deploy-rolled-back" className="text-sm text-status-ok-text">Rolled back to {job.rollback_to}.</p> : null}
      {job.log ? (
        <details open={failed} data-testid="deploy-log">
          <summary className="cursor-pointer text-xs font-medium text-muted-foreground max-md:flex max-md:min-h-11 max-md:items-center">{failed ? 'Failure log' : 'Log'}</summary>
          <pre className="mt-1 max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg border bg-muted/40 p-2 font-mono text-xs">{job.log}</pre>
        </details>
      ) : null}
    </section>
  )
}

export default function DeployPage() {
  const repo = useRepoId()
  usePageTitle(['Deploy', repo])
  const qc = useQueryClient()
  const first = useRef(true)
  const q = useQuery<DeployManagerView>({
    queryKey: qk.deploy(repo),
    queryFn: () => {
      const refresh = first.current // the first read also fetches the default branch
      first.current = false
      return api.getDeploy(repo, refresh)
    },
    refetchInterval: (query) => (query.state.data?.locked || query.state.data?.job?.state === 'running' ? 2000 : false),
    refetchOnWindowFocus: false,
  })
  const view = q.data
  const running = view?.job?.state === 'running'
  const locked = !!view && (view.locked || running)
  const [picked, setPicked] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)
  // the page is locked to the running job's commit; else the user's pick; else the newest commit that is not in prod
  const selected = (running ? view?.job?.sha : null) ?? picked ?? view?.commits.find((c) => !c.in_prod)?.sha ?? view?.commits[0]?.sha ?? null
  const jobKey = view?.job ? `${view.job.id}:${view.job.state}` : ''
  const release = useQuery<DeployRelease>({
    queryKey: [...qk.deployRelease(repo, selected ?? ''), jobKey],
    queryFn: () => api.getDeployRelease(repo, selected as string),
    enabled: !!selected,
    refetchOnWindowFocus: false,
  })

  const after = (job: DeployJob) => { setConfirming(false); qc.setQueryData<DeployManagerView | undefined>(qk.deploy(repo), (v) => (v ? { ...v, job, locked: true } : v)) }
  const verify = useMutation({
    mutationFn: () => api.startDeployVerify(repo, selected as string),
    onSuccess: after,
    onError: (e: Error) => toast.error('Could not start the verify', { description: e.message }),
  })
  const deploy = useMutation({
    mutationFn: () => api.startDeploy(repo, selected as string),
    onSuccess: after,
    onError: (e: Error) => { setConfirming(false); toast.error('Could not start the deploy', { description: e.message }) },
  })

  const configured = view?.configured ?? false
  const canDeploy = !!view && configured && !locked && !view.deploys_paused && !!selected && !deploy.isPending
  const canVerify = !!view && view.sandbox_configured && !locked && !!selected && !verify.isPending
  const chosen = view?.commits.find((c) => c.sha === selected)
  const unverified = !!chosen && !chosen.verified
  // the paragraphs that say why a button is disabled (only those on screen)
  const deployWhy = !view ? undefined : !configured ? 'deploy-not-configured' : view.deploys_paused ? 'deploy-paused' : locked ? 'deploy-locked' : undefined
  const verifyWhy = !view ? undefined : locked ? 'deploy-locked' : !view.sandbox_configured ? 'deploy-no-sandbox' : undefined

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className={cn('mx-auto max-w-4xl space-y-5 px-4 py-8 sm:px-6 sm:py-10', TAB_BAR_PAD)}>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="flex min-w-0 flex-1 items-center gap-2 text-xl font-semibold"><RocketIcon className="size-5 shrink-0 text-muted-foreground" aria-hidden />Deploy</h1>
          <Button type="button" variant="outline" size="sm" data-testid="deploy-refresh" disabled={q.isFetching || locked} onClick={() => { first.current = true; void q.refetch() }} className="max-md:min-h-11">
            <RefreshCwIcon className={cn('size-4', q.isFetching && 'motion-safe:animate-spin')} aria-hidden />Refresh
          </Button>
        </div>
        {q.isPending ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading commits" data-testid="deploy-skeleton">
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14 w-full rounded-xl" />)}
          </div>
        ) : q.isError || !view ? (
          <p role="alert" data-testid="deploy-error" className="break-words text-sm text-status-fail-text">Couldn’t load the commits: {(q.error as Error | null)?.message ?? 'unknown error'}</p>
        ) : (
          <>
            <p className="text-sm text-muted-foreground">
              The latest {view.commits.length} commits on <code className="font-mono">{view.base}</code>, newest first. Pick the one to ship.
              {view.in_prod_sha ? <> Prod is on <code className="font-mono">{short(view.in_prod_sha)}</code>.</> : null}
            </p>
            {view.deploys_paused ? <p role="alert" id="deploy-paused" data-testid="deploy-paused"className="text-sm text-status-warn-text">All deploys are paused (Global settings).</p> : null}
            {locked ? <p role="status" id="deploy-locked" data-testid="deploy-locked"className="text-sm text-muted-foreground">A {view.job?.kind ?? 'deploy'} is running: the screen is locked to it until it finishes.</p> : null}
            <CommitList commits={view.commits} selected={selected} locked={locked} onPick={(sha) => { setPicked(sha); setConfirming(false) }} />
            {selected ? (
              release.isPending ? <Skeleton className="h-40 w-full rounded-xl" /> : release.isError || !release.data ? (
                <p role="alert" data-testid="deploy-release-error" className="break-words text-sm text-status-fail-text">Couldn’t read the release: {(release.error as Error | null)?.message ?? 'unknown error'}</p>
              ) : <ReleasePanel release={release.data} />
            ) : null}
            {selected ? (
              <div data-testid="deploy-actions" className="space-y-2">
                {unverified && configured ? <p data-testid="deploy-unverified" className="flex items-start gap-1.5 text-xs text-status-warn-text"><TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden />This commit has not been verified. You can still deploy it.</p> : null}
                {!configured ? (
                  <div data-testid="deploy-not-configured" id="deploy-not-configured" className="space-y-1 text-sm text-muted-foreground">
                    <p>No deployment is configured for this repo.</p>
                    {view.problems.length > 0 ? (
                      <ul data-testid="deploy-problems" className="list-disc space-y-0.5 pl-5">
                        {view.problems.map((p) => <li key={p} className="break-words">{p}</li>)}
                      </ul>
                    ) : null}
                    <Link to={`${repoPath(repo, '/settings')}#production`} data-testid="deploy-settings-link" className="inline-block font-medium text-brand underline-offset-2 hover:underline max-md:inline-flex max-md:min-h-11 max-md:items-center">Set it up in the repo settings</Link>
                  </div>
                ) : null}
                <div className="flex flex-wrap items-center gap-2">
                  <Button type="button" variant="outline" data-testid="deploy-verify" disabled={!canVerify} aria-describedby={verifyWhy} onClick={() => verify.mutate()} className="max-md:min-h-11">
                    <ShieldCheckIcon className="size-4" aria-hidden />Verify in a sandbox
                  </Button>
                  {confirming ? (
                    <>
                      <Button type="button" data-testid="deploy-confirm" disabled={!canDeploy} aria-describedby={deployWhy} onClick={() => deploy.mutate()} className="max-md:min-h-11">
                        <RocketIcon className="size-4" aria-hidden />Deploy {chosen ? short(chosen.sha) : ''} to prod
                      </Button>
                      <Button type="button" variant="ghost" onClick={() => setConfirming(false)} className="max-md:min-h-11">Cancel</Button>
                    </>
                  ) : (
                    <Button type="button" data-testid="deploy-go" disabled={!canDeploy} aria-describedby={deployWhy} onClick={() => setConfirming(true)} className="max-md:min-h-11">
                      <RocketIcon className="size-4" aria-hidden />Deploy
                    </Button>
                  )}
                </div>
                {!view.sandbox_configured ? (
                  <p data-testid="deploy-no-sandbox" id="deploy-no-sandbox" className="text-xs text-muted-foreground">Verify needs <code className="font-mono">sandbox_start</code> in <code className="font-mono">prod.yaml</code>.</p>
                ) : null}
              </div>
            ) : null}
            {view.job ? <JobPanel repo={repo} job={view.job} /> : null}
          </>
        )}
      </main>
    </div>
  )
}
