import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, CircleXIcon, ExternalLinkIcon, FlaskConicalIcon, LoaderCircleIcon, PlayIcon, TriangleAlertIcon } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { DisabledReason } from '@/components/hint'
import { api, qk } from '@/lib/api/client'
import type { SmokeCardView, SmokeRunView } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'

const STATE_LABEL: Record<SmokeCardView['state'], string> = { none: 'No suite', suite: 'Suite', invalid: 'Invalid' }

const BLOCKED_TEXT: Record<NonNullable<SmokeCardView['blocked_reason']>, string> = {
  deploying: 'Prod is deploying: wait for it to finish to run smoke now.',
  verify_open: 'A verify run is open: wait for it to finish to run smoke now.',
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

function safeUrl(url: string | null | undefined): string | null {
  return url && /^https?:\/\//i.test(url) ? url : null
}

function Counts({ view }: { view: SmokeCardView }) {
  return (
    <p data-testid="smoke-counts" className="text-sm">
      {plural(view.checks, 'API check', 'API checks')}, {plural(view.flows, 'flow', 'flows')}, {plural(view.tickets, 'ticket spec', 'ticket specs')}
    </p>
  )
}

function LastRun({ repo, view }: { repo: string; view: SmokeCardView }) {
  const run = view.last_run
  if (!run) return <p data-testid="smoke-last-none" className="text-xs text-muted-foreground">No smoke run yet.</p>
  const label = run.source === 'verify' ? 'verify' : 'run now'
  return (
    <p data-testid="smoke-last" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
      {run.ok ? <CircleCheckIcon className="size-4 shrink-0 text-status-ok-text" aria-hidden /> : <CircleXIcon className="size-4 shrink-0 text-status-fail-text" aria-hidden />}
      <span className="text-foreground">Last run ({label}) {formatRelative(run.at)}:</span>
      <span data-testid="smoke-last-counts" className={cn('font-medium', run.total === 0 ? 'text-muted-foreground' : run.ok ? 'text-status-ok-text' : 'text-status-fail-text')}>
        {run.total === 0 ? 'No checks ran' : null}{run.total === 0 ? null : `${run.passed}/${run.total} passed`}{run.failed ? `, ${run.failed} failed` : ''}
      </span>
      {run.source === 'verify' && run.ticket && run.seq ? (
        <Link data-testid="smoke-last-link" to={repoPath(repo, `/runs/${run.ticket}/${run.seq}`)} className="font-medium text-brand underline-offset-2 hover:underline touch-target-inline">
          Open the Smoke tab
        </Link>
      ) : null}
      {run.source === 'manual' ? (
        <a data-testid="smoke-last-report" href={api.smokeRunFileUrl(repo, run.id, 'smoke.json')} target="_blank" rel="noreferrer" className="font-medium text-brand underline-offset-2 hover:underline touch-target-inline">
          Open the report
        </a>
      ) : null}
    </p>
  )
}

function RunResult({ repo, run }: { repo: string; run: SmokeRunView }) {
  if (run.state === 'running') {
    return (
      <p role="status" aria-live="polite" data-testid="smoke-progress" className="flex items-center gap-2 text-sm">
        <LoaderCircleIcon className="size-4 shrink-0 motion-safe:animate-spin" aria-hidden /> Running the smoke tests against prod…
      </p>
    )
  }
  if (run.state === 'interrupted') {
    return <p role="alert" data-testid="smoke-result-error" className="text-sm text-status-fail-text">The run was interrupted (mifal restarted). Run it again.</p>
  }
  if (run.state === 'error' || !run.report) {
    return <p role="alert" data-testid="smoke-result-error" className="break-words text-sm text-status-fail-text">The run crashed: {run.error || 'no report was written'}</p>
  }
  const rep = run.report
  const failed = rep.passes.flatMap((p) => p.results).filter((x) => x.status !== 'pass' && x.status !== 'skipped')
  const ok = rep.errors.length === 0 && rep.summary.failed === 0 && rep.summary.total > 0
  const file = (name: string) => api.smokeRunFileUrl(repo, run.id, name)
  return (
    <div data-testid="smoke-result" role="status" className="space-y-2 rounded-lg border bg-muted/40 p-3 text-sm">
      <p className={cn('flex items-center gap-1.5 font-medium', ok ? 'text-status-ok-text' : 'text-status-fail-text')}>
        {ok ? <CircleCheckIcon className="size-4 shrink-0" aria-hidden /> : <CircleXIcon className="size-4 shrink-0" aria-hidden />}
        {rep.summary.passed}/{rep.summary.total} passed{rep.summary.failed ? `, ${rep.summary.failed} failed` : ''}
      </p>
      {rep.errors.map((e) => <p key={e} className="break-words text-xs text-status-fail-text">{e}</p>)}
      {rep.warnings.map((w) => <p key={w} className="break-words text-xs text-muted-foreground">{w}</p>)}
      {failed.length ? (
        <ul className="max-h-64 space-y-1.5 overflow-auto" data-testid="smoke-failed">
          {failed.map((f) => (
            <li key={`${f.kind}-${f.name}`} className="min-w-0 text-xs">
              <span className="font-medium break-words">{f.name}</span>
              {f.error ? <span className="block break-words text-muted-foreground">{f.error}</span> : null}
              <span className="flex flex-wrap gap-x-3">
                {f.artifacts?.screenshot ? <a href={file(f.artifacts.screenshot)} target="_blank" rel="noreferrer" className="font-medium underline-offset-2 hover:underline touch-target-inline">Screenshot</a> : null}
                {f.artifacts?.trace ? <a href={file(f.artifacts.trace)} download className="font-medium underline-offset-2 hover:underline touch-target-inline">Trace</a> : null}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
      <a data-testid="smoke-report-link" href={file('smoke.json')} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-medium underline-offset-2 hover:underline touch-target-inline">
        smoke.json (the report)<ExternalLinkIcon className="size-3" aria-hidden />
      </a>
    </div>
  )
}

export function SmokeCard({ repo, onWizard }: { repo: string; onWizard?: () => void }) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: qk.smokeCard(repo),
    queryFn: () => api.getSmokeCard(repo),
    staleTime: 15_000,
    refetchOnWindowFocus: false,
  })
  const view = q.data
  const [runId, setRunId] = useState<string | null>(null)
  const [dismissed, setDismissed] = useState<string | null>(null)
  // a run started elsewhere (or before a reload) is picked up from the card; a dismissed one stays dismissed
  const candidate = runId ?? view?.running?.id ?? null
  const activeId = candidate !== null && candidate !== dismissed ? candidate : null
  const run = useQuery({
    queryKey: qk.smokeRun(repo, activeId ?? ''),
    queryFn: () => api.getSmokeRun(repo, activeId as string),
    enabled: activeId !== null,
    refetchInterval: (query) => (query.state.data && query.state.data.state !== 'running' ? false : 2000),
  })
  const runState = run.data?.state
  useEffect(() => {
    if (runState && runState !== 'running') void qc.invalidateQueries({ queryKey: qk.smokeCard(repo) })
  }, [runState, qc, repo])

  const setup = useMutation({
    mutationFn: () => api.startSmokeSetup(repo),
    onSuccess: (v) => { qc.setQueryData(qk.smokeCard(repo), v); toast.success(v.setup_ticket ? `Smoke tests ticket #${v.setup_ticket.number} is in Ready` : 'Smoke tests ticket opened') },
    onError: (e: Error) => toast.error('Could not open the ticket', { description: e.message }),
  })
  const start = useMutation({
    mutationFn: () => api.runSmokeNow(repo),
    onSuccess: (r) => { setRunId(r.id); qc.setQueryData(qk.smokeRun(repo, r.id), r) },
    onError: (e: Error) => toast.error('Could not start the run', { description: e.message }),
  })

  const running = runState === 'running' || (activeId !== null && (run.isPending || (run.isError && !run.data))) || start.isPending
  const ticket = view?.setup_ticket ?? null
  const ticketLink = safeUrl(ticket?.url)
  const needsUrl = view ? !view.prod_url_set : false
  const blocked = view?.blocked_reason ?? null
  const canRun = !!view && view.prod_url_set && view.prod_configured && !running && !blocked
  const runReason = !view ? '' : !view.prod_configured ? 'Set up production first to run smoke now.' : needsUrl ? 'Add the production URL to run smoke now.' : blocked ? BLOCKED_TEXT[blocked] : 'Run smoke now is unavailable.'
  // a newer result (say a verify run that finished later) replaces the one shown here
  const finishedAt = run.data?.finished_at ?? null
  const stale = !!finishedAt && !!view?.last_run && view.last_run.id !== run.data?.id && Date.parse(view.last_run.at) > Date.parse(finishedAt)
  return (
    <div data-testid="smoke-card" className="space-y-3 border-t px-4 py-4 sm:px-5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h3 className="flex min-w-0 flex-1 items-center gap-2 text-sm font-medium">
          <FlaskConicalIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
          Smoke tests
          {view ? (
            <span
              data-testid="smoke-state"
              className={cn(
                'rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset',
                view.state === 'suite' ? 'bg-status-ok/10 text-status-ok-text ring-status-ok/25'
                  : view.state === 'invalid' ? 'bg-status-fail/10 text-status-fail-text ring-status-fail/25'
                    : 'bg-muted text-muted-foreground ring-border',
              )}
            >
              {STATE_LABEL[view.state]}
            </span>
          ) : null}
        </h3>
      </div>
      {q.isPending ? (
        <p role="status" className="text-xs text-muted-foreground">Reading the smoke tests from the default branch…</p>
      ) : q.isError || !view ? (
        <p role="alert" data-testid="smoke-error" className="break-words text-xs text-status-fail-text">Couldn’t load the smoke tests: {(q.error as Error | null)?.message ?? 'unknown error'}</p>
      ) : (
        <>
          {view.state === 'none' ? (
            <p className="text-sm text-muted-foreground" data-testid="smoke-none">
              No <code className="font-mono">smoke/</code> folder on <code className="font-mono">{view.ref || 'the default branch'}</code>, so prod verify only checks that <code className="font-mono">GET /</code> answers.
            </p>
          ) : null}
          {view.state === 'suite' ? <Counts view={view} /> : null}
          {view.state === 'invalid' ? (
            <div role="alert" data-testid="smoke-invalid" className="space-y-1 text-sm">
              <p className="flex items-start gap-1.5 font-medium"><CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-hidden />The smoke tests cannot be loaded:</p>
              <pre className="whitespace-pre-wrap break-words rounded-lg border bg-muted/40 p-2 font-mono text-xs">{view.error}</pre>
            </div>
          ) : null}
          {needsUrl ? (
            <p role="note" data-testid="smoke-no-url" className="flex items-start gap-1.5 text-xs text-muted-foreground">
              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0 text-status-warn-text" aria-hidden />
              <span>
                Smoke needs the production URL, and <code className="font-mono">prod.yaml</code> has none yet.{' '}
                {onWizard ? <button type="button" data-testid="smoke-wizard" className="font-medium underline underline-offset-2" onClick={onWizard}>Open the setup wizard</button> : null}
              </span>
            </p>
          ) : null}
          <LastRun repo={repo} view={view} />
          {activeId && run.data && !stale ? <RunResult repo={repo} run={run.data} /> : null}
          {activeId && run.data && run.data.state !== 'running' && !stale ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
              {finishedAt ? <span data-testid="smoke-run-finished">Finished {formatRelative(finishedAt)}</span> : null}
              <Button type="button" variant="ghost" size="sm" data-testid="smoke-run-dismiss" className="max-md:h-11" onClick={() => { setDismissed(activeId); setRunId(null) }}>Dismiss</Button>
            </div>
          ) : null}
          {activeId && run.isError && !run.data ? (
            <p role="alert" data-testid="smoke-run-error" className="break-words text-xs text-status-fail-text">Couldn’t read the run’s status: {(run.error as Error | null)?.message ?? 'unknown error'}. Reload to check again.</p>
          ) : null}
          {ticket ? (
            <p data-testid="smoke-ticket" className="text-sm">
              Smoke tests ticket{' '}
              {ticketLink ? (
                <a href={ticketLink} target="_blank" rel="noreferrer" aria-label={`Smoke tests ticket #${ticket.number} (opens in a new tab)`} className="inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline touch-target-inline">
                  #{ticket.number}<ExternalLinkIcon className="size-3" aria-hidden />
                </a>
              ) : <span className="font-medium">#{ticket.number}</span>}
              {' '}is open{ticket.run_status ? ` (${ticket.run_status})` : ''}.
            </p>
          ) : null}
          <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
            <DisabledReason reason={ticket ? `Smoke tests ticket #${ticket.number} is already open. Finish it first.` : null} className="max-md:w-full">
              <Button
                type="button" data-testid="smoke-create" variant={view.state === 'suite' ? 'outline' : 'default'}
                className="max-md:h-11 max-md:w-full" disabled={setup.isPending || !!ticket} onClick={() => setup.mutate()}
              >
                {setup.isPending ? <LoaderCircleIcon className="motion-safe:animate-spin" aria-hidden /> : null}
                {view.state === 'suite' ? 'Add more' : 'Create smoke tests'}
              </Button>
            </DisabledReason>
            <DisabledReason
              reason={!canRun && !running ? runReason : running ? 'A smoke run is already going.' : null}
              className="max-md:w-full"
            >
              <Button type="button" variant="outline" data-testid="smoke-run" className="max-md:h-11 max-md:w-full" disabled={!canRun} onClick={() => start.mutate()}>
                {running ? <LoaderCircleIcon className="motion-safe:animate-spin" aria-hidden /> : <PlayIcon aria-hidden />} Run smoke now
              </Button>
            </DisabledReason>
          </div>
          {!canRun && !running ? (
            <p data-testid="smoke-run-reason" className="text-xs text-muted-foreground">
              {runReason}
            </p>
          ) : null}
          <p className="text-xs text-muted-foreground">
            “Create smoke tests” opens one ticket in Ready that writes read-only checks and flows. “Run smoke now” runs the default branch’s suite against prod, one run at a time, and never while prod is deploying.
          </p>
        </>
      )}
    </div>
  )
}
