import { useQuery } from '@tanstack/react-query'
import { TimerIcon } from 'lucide-react'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { api, qk } from '@/lib/api/client'
import type { TestTime, TestTimeFile, TestTimePoint } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

/** A timeout this many times the real duration is probably too generous (the hint turns amber). */
const TIMEOUT_RATIO = 10

/** Seconds as "34 s", "5 min 20 s" or "1 h 5 min". */
export function fmtSeconds(s: number): string {
  const total = Math.round(s)
  if (total < 60) return `${total} s`
  if (total < 3600) return `${Math.floor(total / 60)} min${total % 60 ? ` ${total % 60} s` : ''}`
  const min = Math.floor((total % 3600) / 60)
  return `${Math.floor(total / 3600)} h${min ? ` ${min} min` : ''}`
}

function day(ts: string): string {
  const d = new Date(ts)
  return Number.isNaN(d.getTime()) ? ts : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

const W = 600
const H = 120
const PAD = 6

/** The suite's total over time, one point per recorded base commit. */
function TotalChart({ points }: { points: TestTimePoint[] }) {
  const max = Math.max(...points.map((p) => p.seconds), 1)
  const x = (i: number) => (points.length === 1 ? W / 2 : PAD + (i * (W - 2 * PAD)) / (points.length - 1))
  const y = (v: number) => H - PAD - (v / max) * (H - 2 * PAD)
  const line = points.map((p, i) => `${x(i).toFixed(1)},${y(p.seconds).toFixed(1)}`).join(' ')
  const first = points[0]
  const last = points[points.length - 1]
  const peak = points.reduce((a, p) => (p.seconds > a.seconds ? p : a), first)
  const low = points.reduce((a, p) => (p.seconds < a.seconds ? p : a), first)
  const summary = points.length > 1
    ? `${points.length} commits from ${day(first.at)} to ${day(last.at)}. Lowest ${fmtSeconds(low.seconds)} on ${day(low.at)}, highest ${fmtSeconds(peak.seconds)} on ${day(peak.at)}, latest ${fmtSeconds(last.seconds)} at ${last.short_sha}.`
    : `One commit, ${day(last.at)}: ${fmtSeconds(last.seconds)} at ${last.short_sha}.`
  return (
    <figure className="rounded-xl border bg-card p-3" data-testid="test-time-chart">
      <figcaption className="mb-1 flex flex-wrap items-baseline justify-between gap-x-3 text-xs text-muted-foreground">
        <span>Total test time per commit on the base branch</span>
        <span className="tabular-nums">
          {points.length > 1 ? `${day(first.at)}: ${fmtSeconds(first.seconds)} → ${day(last.at)}: ` : `${day(last.at)}: `}
          <span className="font-semibold text-foreground">{fmtSeconds(last.seconds)}</span>
        </span>
      </figcaption>
      <p className="sr-only" data-testid="test-time-summary">{summary}</p>
      <div className="relative">
        <span aria-hidden data-testid="test-time-max" className="pointer-events-none absolute top-0 left-1 text-[11px] tabular-nums text-muted-foreground">{fmtSeconds(max)}</span>
        <span aria-hidden className="pointer-events-none absolute bottom-0 left-1 text-[11px] tabular-nums text-muted-foreground">0 s</span>
        {points.length === 1 ? (
          <svg viewBox={`0 0 ${W} ${H}`} className="h-28 w-full text-brand" role="img" aria-label={summary} preserveAspectRatio="xMidYMid meet">
            <circle cx={x(0)} cy={y(first.seconds)} r={4} fill="currentColor" />
          </svg>
        ) : (
          <svg viewBox={`0 0 ${W} ${H}`} className="h-28 w-full text-brand" role="img" aria-label={summary} preserveAspectRatio="none">
            <line x1={0} x2={W} y1={H - PAD} y2={H - PAD} stroke="currentColor" strokeOpacity={0.15} vectorEffect="non-scaling-stroke" />
            <polyline points={line} fill="none" stroke="currentColor" strokeWidth={2} vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
          </svg>
        )}
      </div>
    </figure>
  )
}

function FileList({ title, rows, testId, growth, empty }: { title: string; rows: TestTimeFile[]; testId: string; growth?: boolean; empty?: string }) {
  return (
    <div data-testid={testId} className="min-w-0 rounded-xl border bg-card">
      <h3 className="border-b px-3 py-2 text-xs font-medium text-muted-foreground">{title}</h3>
      {rows.length === 0 ? (
        <p className="px-3 py-3 text-sm text-muted-foreground">{empty ?? (growth ? 'Nothing grew yet.' : 'No files.')}</p>
      ) : (
        <ol className="divide-y">
          {rows.map((f) => (
            <li key={f.file} data-testid={`${testId}-row`} className="flex items-baseline justify-between gap-3 px-3 py-1.5 text-sm max-md:flex-wrap">
              <span className="min-w-0 font-mono text-xs break-all">{f.file}</span>
              <span className="shrink-0 tabular-nums">
                {growth && f.delta_s != null && <span className="mr-2 font-medium text-status-warn-text">+{fmtSeconds(f.delta_s)}</span>}
                <span className={growth ? 'text-muted-foreground' : ''}>{fmtSeconds(f.seconds)}</span>
              </span>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

function CheckHint({ check }: { check: NonNullable<TestTime['check']> }) {
  const loose = check.duration_s > 0 && check.timeout_s / check.duration_s >= TIMEOUT_RATIO
  return (
    <p data-testid="test-time-check" data-loose={loose ? 'true' : 'false'}
      className={cn('mt-3 text-sm', loose ? 'text-status-warn-text' : 'text-muted-foreground')}>
      {check.name} took {fmtSeconds(check.duration_s)} of a {check.timeout_s.toLocaleString('en-US')} s timeout
      {loose && ': the timeout is over 10 times what the check needs.'}
    </p>
  )
}

/** The Test time panel (docs/ci.md): the suite's total over time from the CI runs on the base branch, the slowest test
 * files, and the files that grew most in 7 days. Shows an empty state until CI has reported test times. */
export function TestTimePanel() {
  const repo = useRepoId()
  const query = useQuery({ queryKey: qk.testTime(repo), queryFn: () => api.getTestTime(repo), staleTime: 15_000 })
  if (query.isError) {
    return (
      <div className="mb-8">
        <LoadError title="Couldn’t load the test time" error={query.error} onRetry={() => void query.refetch()}
          retrying={query.isFetching} testId="test-time-error" />
      </div>
    )
  }
  if (!query.data) {
    return (
      <section data-testid="test-time-skeleton" aria-busy="true" aria-label="Loading the test time" className="mb-8">
        <Skeleton className="mb-3 h-6 w-32" />
        <div className="space-y-3">
          <Skeleton className="h-40 w-full" />
          <div className="grid gap-3 md:grid-cols-2"><Skeleton className="h-32" /><Skeleton className="h-32" /></div>
        </div>
      </section>
    )
  }
  const data = query.data
  return (
    <section data-testid="test-time-panel" aria-labelledby="test-time-title" className="mb-8">
      <h2 id="test-time-title" className="mb-1 flex items-center gap-2 text-base font-semibold">
        <TimerIcon className="size-4 text-muted-foreground" aria-hidden /> Test time
      </h2>
      <p className="mb-3 text-sm text-muted-foreground">
        How long the server tests take in CI on the base branch, from the JUnit report of every run. A PR that adds more than the budget gets a warning; the merge is never blocked.
      </p>
      {data.totals.length === 0 ? (
        <p data-testid="test-time-empty" className="rounded-xl border border-dashed bg-card px-4 py-6 text-center text-sm text-muted-foreground">
          No CI test times yet. They appear after a CI run on the base branch uploads its JUnit report (<span className="font-mono">server-junit</span>).
        </p>
      ) : (
        <div className="space-y-3">
          <TotalChart points={data.totals} />
          <div className="grid gap-3 md:grid-cols-2">
            <FileList title="Slowest test files" rows={data.slowest} testId="test-time-slowest" />
            <FileList title="Grew most in 7 days" rows={data.growth} testId="test-time-growth" growth empty={data.totals.length < 2 ? 'Needs a second commit to compare.' : undefined} />
          </div>
        </div>
      )}
      {data.check && <CheckHint check={data.check} />}
    </section>
  )
}
