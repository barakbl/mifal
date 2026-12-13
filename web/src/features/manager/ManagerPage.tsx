import { useEffect, useMemo, useRef } from 'react'
import { useSearchParams } from 'react-router'
import { CompassIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Toggle } from '@/components/ui/toggle'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import { useRepoId } from '@/lib/repo'
import { EventRow } from './EventRow'
import { useManagerLog, useManagerSummary, useUndo } from './hooks'
import { KINDS, KIND_LABEL, dayLabel, formatUsd, groupByDay, summaryDays } from './lib'

const ANY = '__any'
const KIND_ITEMS = [{ value: ANY, label: 'All kinds' }, ...KINDS.map((k) => ({ value: k as string, label: KIND_LABEL[k] }))]
const CHIP = 'h-8 rounded-full border border-input px-3 aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-primary-foreground max-md:h-11'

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
  const undo = useUndo(repo)
  const events = useMemo(() => log.data?.pages.flat() ?? [], [log.data])
  const days = useMemo(() => groupByDay(events), [events])
  const oldest = days.length > 0 ? days[days.length - 1].day : undefined
  const summaryWindow = summaryDays(oldest) // widens as "Show older" pages in
  const summary = useManagerSummary(repo, summaryWindow)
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
        {summary.isPending ? (
          <Skeleton className="mb-4 h-12 w-full rounded-xl" data-testid="manager-today-loading" aria-label="Loading today's summary" />
        ) : summary.isError ? (
          <p className="mb-4 rounded-xl border bg-card px-4 py-3 text-sm text-muted-foreground" data-testid="manager-today-error">
            <span className="font-medium text-foreground">Today</span> · Summary unavailable
          </p>
        ) : today && (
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
          <Select value={kind || ANY} items={KIND_ITEMS} onValueChange={(v) => set('kind', v === ANY ? null : (v as string))}>
            <SelectTrigger aria-label="Kind" data-testid="manager-kind" className="max-md:h-11">
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {KIND_ITEMS.map((i) => <SelectItem key={i.value} value={i.value} className="min-h-11 md:min-h-0">{i.label}</SelectItem>)}
            </SelectContent>
          </Select>
          <Toggle variant="outline" pressed={needsMe} onPressedChange={(p) => set('needs_me', p ? '1' : null)} data-testid="manager-needs-me" className={CHIP}>
            Needs me
          </Toggle>
          <Toggle variant="outline" pressed={auto} onPressedChange={(p) => set('auto', p ? '1' : null)} data-testid="manager-auto" className={CHIP}>
            Acted automatically
          </Toggle>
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
                  <h2 className="text-sm font-semibold" title="Days are in UTC" data-testid="manager-day-heading">
                    {dayLabel(d.day)}
                    {dayLabel(d.day) !== d.day && <span className="ml-2 font-normal text-muted-foreground tabular-nums">{d.day}</span>}
                    <span className="ml-1 text-xs font-normal text-muted-foreground">(UTC)</span>
                  </h2>
                  {summaryOf.get(d.day) ? <Summary line={summaryOf.get(d.day)!} /> : !summary.isPending && !summary.isError && (
                    <span className="text-xs text-muted-foreground" data-testid="manager-day-nosummary">No summary for this day</span>
                  )}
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
