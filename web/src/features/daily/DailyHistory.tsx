import { Fragment } from 'react'
import { Link } from 'react-router'
import { ClockIcon, HistoryIcon, Loader2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { formatDuration, formatWhen, groupByMonth, plural, windowLabel } from './format'
import { useDailies } from './hooks'
import { StatusBadge } from './StatusBadge'

const FAILED_TEXT = 'The summary failed; the transcript is saved.'

/** The past dailies of a repo: grouped by month, newest first, a page at a time. `activeId` marks the one that is open. */
export function DailyHistory({ repo, activeId }: { repo: string; activeId?: number }) {
  const q = useDailies(repo)
  if (q.isPending) {
    return (
      <div className="space-y-3" aria-busy="true" aria-label="Loading past dailies" data-testid="daily-history-loading">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24 w-full rounded-xl" />)}
      </div>
    )
  }
  if (q.isError) {
    const status = q.error instanceof Error && 'status' in q.error ? ` (HTTP ${(q.error as { status: number }).status})` : ''
    return (
      <LoadError
        title={`Could not load the past dailies${status}`} error={q.error} onRetry={() => void q.refetch()}
        retrying={q.isFetching} testId="daily-history-error"
      />
    )
  }
  const rows = q.data.pages.flatMap((p) => p.items).filter((r, i, all) => all.findIndex((x) => x.id === r.id) === i)
  const total = q.data.pages[0]?.total ?? 0
  if (rows.length === 0) {
    return (
      <Empty className="border bg-card py-14" data-testid="daily-history-empty">
        <EmptyHeader>
          <EmptyMedia variant="icon"><HistoryIcon /></EmptyMedia>
          <EmptyTitle className="text-base font-semibold">No dailies yet</EmptyTitle>
          <EmptyDescription>A daily saves its transcript, summary and action items here when it ends.</EmptyDescription>
        </EmptyHeader>
        <Button nativeButton={false} render={<Link to={repoPath(repo)} />} className="mt-5 max-md:h-11">Start the first daily</Button>
      </Empty>
    )
  }
  return (
    <div data-testid="daily-history">
      <p className="mb-3 text-sm text-muted-foreground" data-testid="daily-history-count">{total} saved</p>
      {groupByMonth(rows).map((g) => (
        <Fragment key={g.month}>
          <h3 className="mb-2 mt-4 text-xs font-semibold text-muted-foreground">{g.month}</h3>
          <ul className="space-y-2">
            {g.rows.map((d) => (
                <li key={d.id}>
                  <Link
                    to={repoPath(repo, `/dailies/${d.id}`)} aria-current={d.id === activeId ? 'page' : undefined}
                    className={cn(
                      'block rounded-xl border bg-card p-3 outline-none transition-colors hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50 ',
                      d.id === activeId && 'border-primary',
                    )}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold">{formatWhen(d.started_at)}</span>
                      <StatusBadge daily={d} />
                    </span>
                    {d.status === 'summary_failed' && <span className="mt-1 block text-sm text-muted-foreground">{FAILED_TEXT}</span>}
                    {d.since && <span className="mt-1 block text-xs text-muted-foreground" data-testid={`daily-window-${d.id}`}>{windowLabel(d.since, d.window_capped)}</span>}
                    <span className="mt-2 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
                      <ClockIcon className="size-3" aria-hidden /> {formatDuration(d.duration_s)} · {plural(d.participants, 'agent')} · {plural(d.items, 'action item')}
                    </span>
                  </Link>
                </li>
            ))}
          </ul>
        </Fragment>
      ))}
      {q.hasNextPage && (
        <Button variant="outline" className="mt-4 w-full max-md:h-11" onClick={() => void q.fetchNextPage()} disabled={q.isFetchingNextPage}>
          {q.isFetchingNextPage && <Loader2Icon className="animate-spin" />} Load more
        </Button>
      )}
      {q.isFetchNextPageError && <p role="alert" className="mt-2 text-sm text-destructive">Could not load more. Try again.</p>}
    </div>
  )
}
