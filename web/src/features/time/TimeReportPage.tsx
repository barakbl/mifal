import { Hint } from '@/components/hint'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ArrowLeftIcon, RotateCwIcon, TriangleAlertIcon } from 'lucide-react'
import { Link, useSearchParams } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { TAB_BAR_PAD } from '@/components/mobile-tab-bar'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { usePageTitle } from '@/hooks/use-page-title'
import { useRepos } from '@/lib/repo'
import { api, qk } from '@/lib/api/client'
import type { PhaseStat, TicketTime, TimeReport } from '@/lib/api/types'
import { cn } from '@/lib/utils'

const LASTS = [10, 20, 50, 100]
const DEFAULT_LAST = 20

/** One colour per phase (the same order as the server); the legend and the bars share it. The values are CSS variables
 * (`--phase-<id>` in index.css) with a light and a dark value, grouped by hue. */
export const PHASE_COLORS: Record<string, string> = Object.fromEntries(
  ['run_wait', 'planning', 'coding', 'lint', 'typecheck', 'test_wait', 'tests', 'baseline', 'review', 'needs_input', 'feedback', 'merge_wait', 'rebase', 'conflict_fix', 'merge_tests', 'ci', 'merge']
    .map((id) => [id, `var(--phase-${id})`]),
)

const OTHER_COLOR = 'var(--phase-other)'
const phaseColor = (id: string) => PHASE_COLORS[id] ?? OTHER_COLOR

/** Pale phases get an inset ring so they stay visible against the muted bar in light mode. */
const PALE = new Set(['run_wait', 'test_wait', 'needs_input', 'merge_wait', 'planning', 'lint'])
const ringFor = (id: string) => (PALE.has(id) ? 'ring-1 ring-inset ring-foreground/20' : '')

export function fmtMs(ms: number): string {
  const s = Math.round(ms / 1000)
  if (s <= 0) return '–'
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, '0')}s`
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`
}

const pct = (share: number) => `${Math.round(share * 100)}%`

function LoadFlag({ label }: { label: string }) {
  return (
    <Hint text={label}><span role="img" aria-label={label} className="inline-flex align-middle text-amber-600">
      <TriangleAlertIcon className="size-3.5" />
    </span></Hint>
  )
}

function Tile({ label, value, hint, testId }: { label: string; value: string; hint?: string; testId: string }) {
  return (
    <div data-testid={testId} className="rounded-xl border bg-card px-4 py-3">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums tracking-tight">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-muted-foreground">{hint}</div>}
    </div>
  )
}

function Legend({ phases }: { phases: PhaseStat[] }) {
  return (
    <ul data-testid="time-legend" className="flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-muted-foreground">
      {phases.map((p) => (
        <li key={p.id} className="flex items-center gap-1.5">
          <span aria-hidden className={cn('size-2.5 rounded-sm', ringFor(p.id))} style={{ background: phaseColor(p.id) }} />
          {p.label}
        </li>
      ))}
    </ul>
  )
}

function TicketBar({ t, max, labels }: { t: TicketTime; max: number; labels: Map<string, string> }) {
  const ids = Object.keys(t.phases)
  const top = [...ids]
    .sort((a, b) => t.phases[b] - t.phases[a])
    .slice(0, 5)
    .map((id) => `${labels.get(id) ?? id} ${fmtMs(t.phases[id])}`)
    .join(', ')
  return (
    <div
      role="img"
      aria-label={`${t.title}: ${fmtMs(t.total_ms)} in total; ${top}`}
      className="flex h-5 overflow-hidden rounded-md bg-muted"
      style={{ width: `${Math.max(4, (t.total_ms / max) * 100)}%` }}
    >
      {ids.map((id) => (
        <Hint key={id} text={`${labels.get(id) ?? id}: ${fmtMs(t.phases[id])}${t.high_load.includes(id) ? ' (the load was above the core count)' : ''}`}><span
          data-testid={`seg-${id}`}
          className={cn('h-full', ringFor(id), t.high_load.includes(id) && 'bg-[repeating-linear-gradient(45deg,transparent_0_3px,rgb(0_0_0/0.18)_3px_5px)]')}
          style={{ width: `${(t.phases[id] / t.total_ms) * 100}%`, backgroundColor: phaseColor(id) }}
        >
          {t.phases[id] / t.total_ms >= 0.3 && (
            <span aria-hidden className="block truncate px-1.5 text-[10px] leading-5 font-medium text-white [text-shadow:0_0_2px_rgb(0_0_0/0.6)]">
              {labels.get(id) ?? id} {fmtMs(t.phases[id])}
            </span>
          )}
        </span></Hint>
      ))}
    </div>
  )
}

function TicketRow({ t, max, labels, showRepo }: { t: TicketTime; max: number; labels: Map<string, string>; showRepo: boolean }) {
  return (
    <li data-testid="time-ticket" className="flex flex-col gap-1.5 border-b px-3 py-2.5 last:border-b-0 md:flex-row md:items-center md:gap-4">
      <div className="flex min-w-0 items-baseline gap-2 md:w-72 md:shrink-0">
        <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{showRepo ? `${t.repo_name} ` : ''}#{t.number ?? '?'}</span>
        <Hint text={t.title}><span className="truncate text-sm">{t.title}</span></Hint>
      </div>
      <div className="flex min-w-0 flex-1 items-center gap-3">
        <div className="min-w-0 flex-1">{t.total_ms > 0 ? <TicketBar t={t} max={max} labels={labels} /> : <span className="text-xs text-muted-foreground">No timings recorded</span>}</div>
        <span className="w-16 shrink-0 text-right text-xs tabular-nums text-muted-foreground">{fmtMs(t.total_ms)}</span>
        {t.high_load.length > 0 && <LoadFlag label="Some phases ran while the load was above the core count" />}
      </div>
    </li>
  )
}

function PhaseTable({ phases, total }: { phases: PhaseStat[]; total: number }) {
  return (
    <div className="overflow-x-auto rounded-xl border bg-card">
      <table data-testid="time-phases" className="w-full min-w-[28rem] text-sm">
        <thead>
          <tr className="border-b text-left text-xs text-muted-foreground">
            <th className="px-3 py-2 font-medium">Phase</th>
            <th className="px-3 py-2 text-right font-medium">Total</th>
            <th className="px-3 py-2 text-right font-medium">Share</th>
            <th className="px-3 py-2 text-right font-medium">Median per ticket</th>
          </tr>
        </thead>
        <tbody>
          {phases.map((p) => (
            <tr key={p.id} className="border-b last:border-b-0">
              <td className="px-3 py-2">
                <span aria-hidden className={cn('mr-2 inline-block size-2.5 rounded-sm align-middle', ringFor(p.id))} style={{ background: phaseColor(p.id) }} />
                {p.label}
                {p.high_load_tickets > 0 && <> <LoadFlag label={`Ran above the core count in ${p.high_load_tickets} ticket${p.high_load_tickets === 1 ? '' : 's'}`} /></>}
              </td>
              <td className="px-3 py-2 text-right tabular-nums">{fmtMs(p.total_ms)}</td>
              <td className="px-3 py-2 text-right tabular-nums">{pct(p.share)}</td>
              <td className="px-3 py-2 text-right tabular-nums">{fmtMs(p.median_ms)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t font-medium">
            <td className="px-3 py-2">All phases</td>
            <td className="px-3 py-2 text-right tabular-nums">{fmtMs(total)}</td>
            <td className="px-3 py-2" colSpan={2} />
          </tr>
        </tfoot>
      </table>
    </div>
  )
}

function Report({ data, showRepo }: { data: TimeReport; showRepo: boolean }) {
  if (data.tickets.length === 0) {
    return (
      <div data-testid="time-empty" className="rounded-xl border bg-card px-6 py-14 text-center">
        <h2 className="text-base font-semibold">No merged tickets yet</h2>
        <p className="mt-1 text-sm text-muted-foreground">Once a ticket’s PR is merged, the time it took shows up here.</p>
      </div>
    )
  }
  const used = data.phases.filter((p) => p.total_ms > 0)
  const labels = new Map(data.phases.map((p) => [p.id, p.label]))
  const max = Math.max(...data.tickets.map((t) => t.total_ms), 1)
  const tp = data.throughput
  return (
    <>
      {data.summary && <p data-testid="time-summary" className="rounded-xl border bg-card px-4 py-3 text-sm">{data.summary}</p>}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile testId="tp-merged" label={`Merged in ${tp.days} days`} value={String(tp.merged)} />
        <Tile testId="tp-hour" label="Per hour" value={tp.per_hour.toFixed(2)} />
        <Tile testId="tp-day" label="Per day" value={tp.per_day.toFixed(1)} />
        <Tile testId="tp-median" label="Median ticket" value={fmtMs(medianOf(data.tickets.map((t) => t.total_ms)))} hint={`of the last ${data.tickets.length}`} />
      </div>
      <section className="flex flex-col gap-3">
        <h2 className="text-sm font-medium">Per ticket</h2>
        <Legend phases={used} />
        <ul className="overflow-hidden rounded-xl border bg-card">
          {data.tickets.map((t) => <TicketRow key={`${t.repo}:${t.number}:${t.pr}`} t={t} max={max} labels={labels} showRepo={showRepo} />)}
        </ul>
      </section>
      <section className="flex flex-col gap-3">
        <h2 className="text-sm font-medium">Per phase</h2>
        <PhaseTable phases={used} total={data.total_ms} />
        {used.some((p) => p.high_load_tickets > 0) && (
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><LoadFlag label="Load above the core count" /> The machine’s load average was above its core count while this phase ran, so it may have been slower than usual.</p>
        )}
      </section>
    </>
  )
}

function medianOf(xs: number[]): number {
  if (xs.length === 0) return 0
  const s = [...xs].sort((a, b) => a - b)
  const mid = Math.floor(s.length / 2)
  return s.length % 2 ? s[mid] : Math.round((s[mid - 1] + s[mid]) / 2)
}

function Loading() {
  return (
    <div data-testid="time-skeleton" aria-busy="true" aria-label="Loading the time report" className="flex flex-col gap-4">
      <Skeleton className="h-12" />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-20" />)}</div>
      <div className="flex flex-col gap-2">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-8" style={{ width: `${95 - i * 12}%` }} />)}</div>
    </div>
  )
}

export default function TimeReportPage() {
  const [params, setParams] = useSearchParams()
  const repo = params.get('repo')
  usePageTitle(['Where the time goes', repo])
  const asked = Number(params.get('last'))
  const last = LASTS.includes(asked) ? asked : DEFAULT_LAST
  const q = useQuery({
    queryKey: qk.timeReport(repo, last),
    queryFn: () => api.getTimeReport({ repo: repo ? [repo] : [], last }),
    placeholderData: keepPreviousData,
  })
  const repos = useRepos().data?.repos ?? []
  const setRepo = (id: string) => {
    const next = new URLSearchParams(params)
    if (id) next.set('repo', id)
    else next.delete('repo')
    setParams(next, { replace: true })
  }
  const setLast = (n: number) => {
    const next = new URLSearchParams(params)
    if (n === DEFAULT_LAST) next.delete('last')
    else next.set('last', String(n))
    setParams(next, { replace: true })
  }
  return (
    <div className={cn('min-h-dvh', TAB_BAR_PAD)}>
      <SiteHeader />
      <main className="mx-auto flex max-w-5xl flex-col gap-4 px-3 py-5 sm:px-6 sm:py-8">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-0 flex-1">
            <Button variant="ghost" size="sm" className="-ml-2 mb-1" nativeButton={false} render={<Link to={repo ? `/dashboard?repo=${encodeURIComponent(repo)}` : '/dashboard'} />}>
              <ArrowLeftIcon /> Dashboard
            </Button>
            <h1 className="text-2xl font-semibold tracking-tight">Where the time goes</h1>
            <p className="mt-1 text-sm text-muted-foreground">How the last merged tickets spent their time, by phase.</p>
          </div>
          {repos.length > 1 && (
            <label className="flex items-center gap-2 text-sm text-muted-foreground">
              Repo
              <select
                aria-label="Repo" data-testid="time-repo" value={repo ?? ''} onChange={(e) => setRepo(e.target.value)}
                className="h-9 max-w-48 rounded-md border bg-background px-2 text-sm text-foreground max-md:h-11"
              >
                <option value="">All repos</option>
                {repos.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            </label>
          )}
          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            Last
            <select
              aria-label="How many tickets"
              value={last}
              onChange={(e) => setLast(Number(e.target.value))}
              className="h-9 rounded-md border bg-background px-2 text-sm text-foreground max-md:h-11"
            >
              {LASTS.map((n) => <option key={n} value={n}>{n} tickets</option>)}
            </select>
          </label>
        </div>
        {q.isError && !q.data ? (
          <div role="alert" data-testid="time-error" className="flex flex-col items-center rounded-xl border bg-card px-6 py-14 text-center">
            <div className="mb-4 grid size-11 place-items-center rounded-full bg-destructive/10 text-destructive"><TriangleAlertIcon className="size-5" /></div>
            <h2 className="text-base font-semibold">Couldn’t load the time report</h2>
            <p className="mt-1 max-w-sm text-sm text-muted-foreground">{(q.error as Error)?.message || 'The server did not respond.'}</p>
            <Button variant="outline" className="mt-5 max-md:h-11" onClick={() => void q.refetch()} disabled={q.isFetching}>
              <RotateCwIcon className={q.isFetching ? 'animate-spin' : ''} /> Retry
            </Button>
          </div>
        ) : !q.data ? (
          <Loading />
        ) : (
          <div aria-busy={q.isPlaceholderData} className={cn('flex flex-col gap-4 transition-opacity', q.isPlaceholderData && 'opacity-60')}>
            {q.isError && (
              <div role="alert" data-testid="time-refresh-error" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm">
                <span className="flex items-center gap-2"><TriangleAlertIcon className="size-4 shrink-0 text-destructive" aria-hidden /> Couldn’t refresh the time report. Showing the last result.</span>
                <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => void q.refetch()} disabled={q.isFetching}>
                  <RotateCwIcon className={q.isFetching ? 'animate-spin' : ''} /> Retry
                </Button>
              </div>
            )}
            <Report data={q.data} showRepo={!repo && q.data.repos.length > 1} />
          </div>
        )}
      </main>
    </div>
  )
}
