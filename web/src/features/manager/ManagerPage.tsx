import { useEffect, useMemo, useRef } from 'react'
import { useSearchParams } from 'react-router'
import { CompassIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { EventRow } from './EventRow'
import { useManagerLog, useManagerSummary, useUndo } from './hooks'
import { KINDS, KIND_LABEL, formatUsd, groupByDay } from './lib'

const CHIP = 'inline-flex h-8 items-center rounded-full border px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11'

function Summary({ line }: { line: { handled_alone: number; waiting: number; cost_usd: number } }) {
  return (
    <span className="text-xs text-muted-foreground tabular-nums" data-testid="manager-day-summary">
      Handled alone {line.handled_alone} · waiting for you {line.waiting} · {formatUsd(line.cost_usd)}
    </span>
  )
}

/** The board manager's activity log (docs/manager.md): what it saw, decided and did, newest first, with Undo. */
export default function ManagerPage() {
  usePageTitle(['Manager'])
  const repo = useRepoId()
  const [params, setParams] = useSearchParams()
  const kind = params.get('kind') ?? ''
  const needsMe = params.get('needs_me') === '1'
  const auto = params.get('auto') === '1'
  const problem = params.get('problem')
  const set = (k: string, v: string | null) => {
    const next = new URLSearchParams(params)
    if (v) next.set(k, v)
    else next.delete(k)
    setParams(next, { replace: true })
  }
  const log = useManagerLog(repo, { kind: kind || undefined, needs_me: needsMe || undefined, auto: auto || undefined })
  const summary = useManagerSummary(repo)
  const undo = useUndo(repo)
  const events = useMemo(() => log.data?.pages.flat() ?? [], [log.data])
  const days = useMemo(() => groupByDay(events), [events])
  const summaryOf = useMemo(() => new Map((summary.data ?? []).map((d) => [d.day, d])), [summary.data])
  const today = summary.data?.[0]
  const firstHit = problem ? events.find((e) => e.problem_key === problem)?.id : undefined
  const scrolled = useRef<number | null>(null)
  useEffect(() => {
    if (firstHit == null || scrolled.current === firstHit) return
    scrolled.current = firstHit
    document.getElementById(`event-${firstHit}`)?.scrollIntoView?.({ block: 'center' })
  }, [firstHit])
  const filtered = Boolean(kind || needsMe || auto)
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6 sm:py-10">
        <PageHeader title="Manager" description="What the board manager saw, decided and did, newest first." />
        {today && (
          <p className="mb-4 rounded-xl border bg-card px-4 py-3 text-sm" data-testid="manager-today">
            <span className="font-medium">Today</span> · <Summary line={today} />
          </p>
        )}
        {problem && (
          <p className="mb-3 flex items-center gap-2 text-sm" data-testid="manager-problem-filter">
            The entries of this problem are highlighted.
            <Button type="button" variant="outline" size="xs" onClick={() => set('problem', null)}>Clear</Button>
          </p>
        )}
        <div className="mb-4 flex flex-wrap items-center gap-2" role="group" aria-label="Filters">
          <select
            aria-label="Kind" value={kind} data-testid="manager-kind" onChange={(e) => set('kind', e.target.value || null)}
            className="h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11"
          >
            <option value="">All kinds</option>
            {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </select>
          <button
            type="button" aria-pressed={needsMe} data-testid="manager-needs-me" onClick={() => set('needs_me', needsMe ? null : '1')}
            className={cn(CHIP, needsMe ? 'border-primary bg-primary text-primary-foreground' : 'bg-transparent')}
          >
            Needs me
          </button>
          <button
            type="button" aria-pressed={auto} data-testid="manager-auto" onClick={() => set('auto', auto ? null : '1')}
            className={cn(CHIP, auto ? 'border-primary bg-primary text-primary-foreground' : 'bg-transparent')}
          >
            Acted automatically
          </button>
        </div>
        {log.isPending ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading the manager log">
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14 w-full" />)}
          </div>
        ) : log.isError ? (
          <LoadError title="Couldn’t load the manager log" error={log.error as Error} onRetry={() => void log.refetch()} retrying={log.isFetching} testId="manager-error" />
        ) : events.length === 0 ? (
          <div data-testid="manager-empty" className="flex flex-col items-center rounded-xl border border-dashed bg-card/50 px-6 py-12 text-center">
            <div aria-hidden className="mb-3 grid size-10 place-items-center rounded-full bg-muted text-muted-foreground"><CompassIcon className="size-5" /></div>
            <h3 className="text-sm font-semibold">{filtered ? 'Nothing matches these filters' : 'Nothing yet'}</h3>
            <p className="mt-1 max-w-sm text-sm text-balance text-muted-foreground">
              {filtered ? 'Clear a filter to see more.' : 'When the board manager sees a problem, it shows up here.'}
            </p>
          </div>
        ) : (
          <div className="space-y-6">
            {days.map((d) => (
              <section key={d.day} aria-label={d.day} data-testid="manager-day">
                <div className="mb-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
                  <h2 className="text-sm font-semibold">{d.day}</h2>
                  {summaryOf.get(d.day) && <Summary line={summaryOf.get(d.day)!} />}
                </div>
                <ul className="divide-y overflow-hidden rounded-xl border bg-card">
                  {d.events.map((e) => (
                    <EventRow
                      key={e.id} e={e} highlighted={problem != null && e.problem_key === problem}
                      undoing={undo.isPending && undo.variables === e.id} onUndo={(id) => undo.mutate(id)}
                    />
                  ))}
                </ul>
              </section>
            ))}
            {log.hasNextPage && (
              <div className="text-center">
                <Button type="button" variant="outline" className="max-md:h-11" data-testid="manager-more" disabled={log.isFetchingNextPage} onClick={() => void log.fetchNextPage()}>
                  Show older
                </Button>
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  )
}
