import { useMemo } from 'react'
import { AlertTriangleIcon, DownloadIcon } from 'lucide-react'
import { Skeleton } from '@/components/ui/skeleton'
import { api } from '@/lib/api/client'
import type { SmokePass, SmokeReport, SmokeResult } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { CopyButton } from './common'
import { useStepFile } from './hooks'

const PASS_LABEL: Record<SmokePass['name'], string> = { base: 'Base (toggle Off)', feature: 'Feature (toggle on Testers)', single: 'All checks' }

function parse(text: string): SmokeReport | null {
  try {
    return JSON.parse(text) as SmokeReport
  } catch {
    return null
  }
}

function StatusBadge({ status }: { status: SmokeResult['status'] }) {
  const ok = status === 'pass'
  return (
    <span
      className={cn(
        'inline-flex shrink-0 items-center rounded-full px-2 py-0.5 text-[11px] font-semibold uppercase',
        ok ? 'bg-status-ok/12 text-status-ok-text' : status === 'skipped' ? 'bg-muted text-muted-foreground' : 'bg-status-fail/12 text-status-fail-text',
      )}
    >
      {status}
    </span>
  )
}

function ResultRow({ r, url }: { r: SmokeResult; url: (name: string) => string }) {
  const a = r.artifacts
  const failed = r.status !== 'pass' && r.status !== 'skipped'
  return (
    <li data-testid="smoke-result" className="space-y-2 px-3 py-2">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <StatusBadge status={r.status} />
        <span className="rounded bg-muted px-1.5 font-mono text-[10.5px] text-muted-foreground">{r.kind}</span>
        <span className="min-w-0 flex-1 break-words text-sm font-medium">{r.name}</span>
        <span className="font-mono text-[11px] text-muted-foreground tabular-nums">{r.duration_ms} ms</span>
      </div>
      {failed && r.error && <pre className="max-h-48 overflow-auto rounded-md bg-muted/60 p-2 font-mono text-[11px] break-words whitespace-pre-wrap">{r.error}</pre>}
      {a.screenshot && (
        <a href={url(a.screenshot)} target="_blank" rel="noreferrer" className="block min-h-32 w-fit rounded-md bg-muted/40">
          <img src={url(a.screenshot)} alt={`Screenshot of ${r.name}`} loading="lazy" className="max-h-56 max-w-full rounded-md border" />
        </a>
      )}
      {(a.trace || a.har) && (
        <div className="space-y-1 text-xs">
          <div className="flex flex-wrap items-center gap-x-4">
            {a.trace && (
              <a href={url(a.trace)} download className="inline-flex items-center gap-1 py-1.5 font-medium text-primary underline-offset-2 hover:underline">
                <DownloadIcon className="size-3.5" />Playwright trace
              </a>
            )}
            {a.har && (
              <a href={url(a.har)} download className="inline-flex items-center gap-1 py-1.5 font-medium text-primary underline-offset-2 hover:underline">
                <DownloadIcon className="size-3.5" />HAR
              </a>
            )}
          </div>
          {a.trace && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-muted-foreground">Open the trace with</span>
              <code className="rounded bg-muted px-1 font-mono text-[11px]">npx playwright show-trace trace.zip</code>
              <CopyButton text="npx playwright show-trace trace.zip" label="Copy the show-trace command" />
            </div>
          )}
        </div>
      )}
    </li>
  )
}

export function SmokeView({ ticket, seq, step }: { ticket: string; seq: number; step: string }) {
  const repo = useRepoId()
  const q = useStepFile(ticket, seq, step, 'smoke.json')
  const report = useMemo(() => (q.data ? parse(q.data) : null), [q.data])
  const url = (name: string) => api.stepFileUrl(repo, ticket, seq, step, name)
  if (q.isPending) return <Skeleton className="h-24 w-full" aria-label="Loading" />
  if (q.isError) return <p className="text-sm text-muted-foreground">The smoke report is not available.</p>
  if (!report) {
    return (
      <p className="text-sm text-muted-foreground">
        The smoke report could not be read (it may be incomplete).{' '}
        <a href={url('smoke.json')} download className="font-medium text-primary underline-offset-2 hover:underline touch-target-inline">Download smoke.json</a>
      </p>
    )
  }
  return (
    <div className="space-y-3" data-testid="smoke-view">
      <p className="text-sm">
        <span className={cn('font-semibold', report.summary.failed > 0 ? 'text-status-fail-text' : 'text-status-ok-text')}>{report.summary.passed}/{report.summary.total} passed</span>
        <span className="text-muted-foreground"> against </span>
        <span className="font-mono text-xs break-all">{report.base_url}</span>
      </p>
      {[...report.warnings, ...report.errors.map((e) => `Error: ${e}`)].map((w, i) => (
        <p key={`${i}-${w}`} role="alert" className="flex items-start gap-2 rounded-lg border border-status-fail/35 bg-status-fail/8 px-3 py-2 text-xs">
          <AlertTriangleIcon className="mt-0.5 size-3.5 shrink-0 text-status-fail-text" />
          <span className="break-words">{w}</span>
        </p>
      ))}
      {report.passes.map((p) => (
        <section key={p.name} className="overflow-hidden rounded-lg border bg-card" aria-label={PASS_LABEL[p.name]}>
          <h5 className="flex items-center gap-2 bg-muted/50 px-3 py-1.5 text-xs font-semibold">
            <span className="min-w-0 flex-1 truncate">{PASS_LABEL[p.name]}</span>
            {p.summary.failed > 0 && <span className="font-mono font-normal text-status-fail-text">{p.summary.failed} failed</span>}
            <span className="font-mono font-normal text-muted-foreground">{p.summary.passed}/{p.summary.total}</span>
          </h5>
          {p.results.length === 0 ? (
            <p className="px-3 py-2 text-xs text-muted-foreground">No checks ran in this pass.</p>
          ) : (
            <ul className="divide-y">
              {p.results.map((r, i) => <ResultRow key={`${r.kind}-${r.name}-${i}`} r={r} url={url} />)}
            </ul>
          )}
        </section>
      ))}
    </div>
  )
}
