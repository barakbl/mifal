import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, CircleXIcon, DownloadIcon, ExternalLinkIcon, LoaderCircleIcon, PlayIcon, PlusIcon, TriangleAlertIcon } from 'lucide-react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { SmokeCardStatus, SmokeLastRun, SmokeRunState } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'

const POLL_MS = 1500

function safeUrl(url: string | null | undefined): string | null {
  return url && /^https?:\/\//i.test(url) ? url : null
}

function Counts({ s }: { s: SmokeCardStatus }) {
  const items: [number, string][] = [[s.api_checks, 'API check'], [s.flows, 'flow'], [s.ticket_specs, 'ticket spec']]
  return (
    <ul data-testid="smoke-counts" className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {items.map(([n, label]) => <li key={label}><span className="font-semibold tabular-nums">{n}</span> {label}{n === 1 ? '' : 's'}</li>)}
    </ul>
  )
}

function Outcome({ ok, passed, total }: { ok: boolean; passed: number; total: number }) {
  return (
    <span className={cn('inline-flex items-center gap-1 font-medium', ok ? 'text-status-ok' : 'text-status-fail')}>
      {ok ? <CircleCheckIcon className="size-3.5" aria-hidden /> : <CircleXIcon className="size-3.5" aria-hidden />}
      {passed}/{total} passed
    </span>
  )
}

function LastRun({ repo, run }: { repo: string; run: SmokeLastRun }) {
  return (
    <div data-testid="smoke-last-run" data-ok={run.ok} className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border bg-muted/30 px-3 py-2 text-xs">
      <span className="text-muted-foreground">Last run ({run.source === 'verify' ? 'verify' : 'run now'})</span>
      <time dateTime={run.at} className="text-muted-foreground">{new Date(run.at).toLocaleString()}</time>
      {run.total > 0 ? <Outcome ok={run.ok} passed={run.passed} total={run.total} /> : <span className="font-medium text-status-fail">failed</span>}
      {run.failed > 0 && <span className="text-status-fail">{run.failed} failed</span>}
      {run.error && <span className="min-w-0 break-words text-status-fail">{run.error}</span>}
      {run.source === 'verify' && run.ticket && run.seq != null && (
        <Link data-testid="smoke-last-run-link" to={repoPath(repo, `/runs/${encodeURIComponent(run.ticket)}/${run.seq}`)} className="inline-flex items-center gap-1 font-medium text-primary underline-offset-2 hover:underline max-md:py-1.5">
          Smoke tab (#{run.ticket})<ExternalLinkIcon className="size-3" aria-hidden />
        </Link>
      )}
      {run.source === 'manual' && run.run_id && (
        <a data-testid="smoke-last-run-link" href={api.smokeRunFileUrl(repo, run.run_id, 'smoke.json')} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-primary underline-offset-2 hover:underline max-md:py-1.5">
          smoke.json<ExternalLinkIcon className="size-3" aria-hidden />
        </a>
      )}
    </div>
  )
}

function RunResult({ repo, run }: { repo: string; run: SmokeRunState }) {
  if (run.status === 'running') {
    return (
      <div data-testid="smoke-run-progress" role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
        <LoaderCircleIcon className="size-4 animate-spin" aria-hidden />Running the suite against prod…
      </div>
    )
  }
  if (run.status === 'error' || !run.report) {
    return (
      <div data-testid="smoke-run-result" data-ok="false" role="alert" className="flex items-start gap-2 text-sm">
        <CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail" aria-hidden />
        <span className="min-w-0 break-words">The run did not finish: {run.error ?? 'no report'}</span>
      </div>
    )
  }
  const { report } = run
  const failed = report.passes.flatMap((p) => p.results).filter((r) => r.status !== 'pass' && r.status !== 'skipped')
  const file = (name: string) => api.smokeRunFileUrl(repo, run.id, name)
  return (
    <div data-testid="smoke-run-result" data-ok={run.ok} className="space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Outcome ok={run.ok} passed={report.summary.passed} total={report.summary.total} />
        <a href={file('smoke.json')} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 py-1 text-xs font-medium text-primary underline-offset-2 hover:underline">
          <DownloadIcon className="size-3.5" aria-hidden />smoke.json
        </a>
      </div>
      {report.errors.map((e) => <p key={e} className="break-words text-xs text-status-fail">{e}</p>)}
      {failed.length > 0 && (
        <ul className="divide-y rounded-lg border text-xs">
          {failed.map((r) => (
            <li key={`${r.kind}-${r.name}`} data-testid="smoke-run-failure" className="space-y-1 px-3 py-2">
              <p className="break-words"><span className="font-medium">{r.name}</span> <span className="text-muted-foreground">({r.kind}, {r.status})</span></p>
              {r.error && <p className="break-words font-mono text-[11px] whitespace-pre-wrap text-status-fail">{r.error.split('\n')[0]}</p>}
              <div className="flex flex-wrap gap-x-4">
                {([['screenshot', 'Screenshot'], ['trace', 'Trace'], ['har', 'HAR']] as const).map(([k, label]) => r.artifacts[k] && (
                  <a key={k} href={file(r.artifacts[k]!)} target="_blank" rel="noreferrer" className="py-1 font-medium text-primary underline-offset-2 hover:underline">{label}</a>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function SmokeBody({ repo, onWizard }: { repo: string; onWizard: () => void }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: qk.smoke(repo), queryFn: () => api.getSmoke(repo), staleTime: 15_000, refetchOnWindowFocus: false })
  const [runId, setRunId] = useState<string | null>(null)
  const status = q.data
  const activeRun = runId ?? status?.running_run ?? null
  const run = useQuery({
    queryKey: qk.smokeRun(repo, activeRun ?? ''),
    queryFn: () => api.getSmokeRun(repo, activeRun!),
    enabled: activeRun != null,
    refetchInterval: (query) => (query.state.data?.status === 'running' || !query.state.data ? POLL_MS : false),
  })
  const runState = run.data
  const running = runState?.status === 'running'

  // The suite's last run changes when a run ends: reload the status once per finished run.
  const reloaded = useRef<string | null>(null)
  useEffect(() => {
    if (runState && runState.status !== 'running' && reloaded.current !== runState.id) {
      reloaded.current = runState.id
      void qc.invalidateQueries({ queryKey: qk.smoke(repo) })
    }
  }, [runState, qc, repo])

  const setup = useMutation({
    mutationFn: () => api.smokeSetup(repo),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: qk.smoke(repo) })
      const href = safeUrl(r.url)
      toast.success(r.created ? `Opened ticket #${r.number}` : `A smoke-setup ticket is already open (#${r.number})`, {
        description: r.created ? 'It is in Ready: the agents write the suite.' : undefined,
        action: href ? { label: 'Open', onClick: () => window.open(href, '_blank', 'noopener,noreferrer') } : undefined,
      })
    },
    onError: (e: Error) => toast.error('Could not open the ticket', { description: e.message }),
  })
  const start = useMutation({
    mutationFn: () => api.smokeRun(repo),
    onSuccess: (r) => setRunId(r.id),
    onError: (e: Error & { status?: number }) =>
      toast.error(e.status === 409 ? 'Smoke cannot run now' : 'Could not start the run', { description: e.message }),
  })

  if (q.isPending) {
    return (
      <div data-testid="smoke-loading" role="status" aria-label="Loading smoke tests" className="space-y-2 px-4 py-4 sm:px-5">
        <Skeleton className="h-4 w-1/3" /><Skeleton className="h-10 w-full" />
      </div>
    )
  }
  if (q.isError || !status) {
    return (
      <div role="alert" data-testid="smoke-error" className="flex items-start gap-3 px-4 py-4 sm:px-5">
        <CircleXIcon className="mt-0.5 size-5 shrink-0 text-status-fail" aria-hidden />
        <div className="min-w-0 text-sm">
          <p className="font-medium">Couldn’t load the smoke tests</p>
          <p className="mt-0.5 break-words text-xs text-muted-foreground">{(q.error as Error | null)?.message}</p>
          <Button type="button" variant="outline" size="sm" className="mt-2 max-md:h-11" onClick={() => void q.refetch()}>Try again</Button>
        </div>
      </div>
    )
  }

  const ticketUrl = safeUrl(status.setup_ticket_url)
  const canRun = !status.prod_url_missing && !running && !start.isPending
  return (
    <div data-testid="smoke-card" data-state={status.state} className="space-y-3 px-4 py-4 sm:px-5">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <p className="text-sm font-medium">Smoke tests</p>
        <span className="text-xs text-muted-foreground">from <span className="font-mono">{status.branch || 'the default branch'}</span></span>
      </div>

      {status.state === 'none' && (
        <p data-testid="smoke-none" className="text-sm text-muted-foreground">
          No <span className="font-mono">smoke/</span> folder: verify only checks that <span className="font-mono">GET /</span> answers, so coverage is minimal.
        </p>
      )}
      {status.state === 'suite' && <Counts s={status} />}
      {status.state === 'invalid' && (
        <div data-testid="smoke-invalid" role="alert" className="flex items-start gap-2 rounded-lg border border-status-fail/30 bg-status-fail/5 p-3">
          <CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail" aria-hidden />
          <div className="min-w-0 text-sm">
            <p className="font-medium">The smoke suite is invalid</p>
            <pre className="mt-1 max-h-40 overflow-auto font-mono text-xs break-words whitespace-pre-wrap text-muted-foreground">{status.error}</pre>
          </div>
        </div>
      )}

      {status.prod_url_missing && (
        <div data-testid="smoke-no-url" className="flex items-start gap-2 text-sm">
          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-status-warn" aria-hidden />
          <p className="min-w-0">
            Smoke needs the production URL, and <span className="font-mono">prod.yaml</span> has none yet.{' '}
            <button type="button" data-testid="smoke-wizard-link" onClick={onWizard} className="font-medium text-primary underline underline-offset-2 max-md:py-1.5">Open the setup wizard</button>
          </p>
        </div>
      )}

      {status.last_run && <LastRun repo={repo} run={status.last_run} />}

      {status.setup_ticket != null && (
        <p data-testid="smoke-ticket-open" className="text-xs text-muted-foreground">
          A smoke-setup ticket is open:{' '}
          {ticketUrl
            ? <a href={ticketUrl} target="_blank" rel="noreferrer" className="font-medium text-primary underline underline-offset-2">#{status.setup_ticket}</a>
            : <span className="font-medium">#{status.setup_ticket}</span>}
        </p>
      )}

      <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        <Button type="button" data-testid="smoke-setup" className="max-md:h-11" variant={status.state === 'none' ? 'default' : 'outline'} disabled={setup.isPending} onClick={() => setup.mutate()}>
          {setup.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <PlusIcon aria-hidden />}
          {status.state === 'suite' ? 'Add more' : 'Create smoke tests'}
        </Button>
        <Button type="button" data-testid="smoke-run" variant="outline" className="max-md:h-11" disabled={!canRun} onClick={() => start.mutate()}>
          {running || start.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <PlayIcon aria-hidden />}
          Run smoke now
        </Button>
      </div>

      {runState && <RunResult repo={repo} run={runState} />}
      {run.isError && <p role="alert" className="text-xs break-words text-status-fail">Couldn’t read the run: {(run.error as Error).message}</p>}
    </div>
  )
}

/** The Smoke tests card of Settings → Production (docs/smoke.md, "Getting a suite"). Behind `mifal-181-smoke-card`. */
export function SmokeCard({ repo, onWizard }: { repo: string; onWizard: () => void }) {
  const g = useQuery({ queryKey: qk.globalSettings, queryFn: () => api.getGlobalSettings(), staleTime: 30_000, retry: false })
  if (g.data?.smoke_card !== true) return null
  return <SmokeBody repo={repo} onWizard={onWizard} />
}
