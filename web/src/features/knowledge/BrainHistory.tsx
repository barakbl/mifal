import { useQuery } from '@tanstack/react-query'
import { ArrowLeftIcon } from 'lucide-react'
import { Link } from 'react-router'
import { LoadError } from '@/features/settings/layout'
import { BRAIN_LABEL, codeLabel } from '@/features/dashboard/brainLib'
import { api, qk } from '@/lib/api/client'
import type { BrainItem, BrainStatKey } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { Skeleton } from '@/components/ui/skeleton'

const fmt = (iso: string | null): string => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : '')

function Item({ item }: { item: BrainItem }) {
  return (
    <li data-testid="brain-history-item" className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-4 py-3">
      <div className="min-w-0 flex-1 basis-56">
        {item.exists && item.repo ? (
          <Link to={`${repoPath(item.repo, '/knowledge')}?view=map&note=${encodeURIComponent(item.id)}`} className="break-words text-sm font-medium hover:underline">{item.title}</Link>
        ) : <p className="break-words text-sm font-medium">{item.title}</p>}
        <p className="break-all text-xs text-muted-foreground">{item.repo ? `${item.repo} · ` : ''}{item.id}</p>
      </div>
      {item.reason && <span className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">{codeLabel(item.reason)}</span>}
      {item.at && <time dateTime={item.at} className="text-xs tabular-nums text-muted-foreground">{fmt(item.at)}</time>}
    </li>
  )
}

/** The rows behind one number of the dashboard's Brain section (#1357): `?view=history&list=<key>&from=&to=&tz=&repos=`.
 *  The window is the one the dashboard resolved, so this list has as many rows as the number said. */
export function BrainHistory({ params }: { params: URLSearchParams }) {
  const list = params.get('list') as BrainStatKey | null
  const from = params.get('from') ?? undefined
  const to = params.get('to') ?? undefined
  const tz = params.get('tz') ?? undefined
  const repos = (params.get('repos') ?? '').split(',').filter(Boolean)
  const query = { from, to, tz, repo: repos.length ? repos : undefined, list: list ?? undefined }
  const q = useQuery({ queryKey: qk.dashboardBrain(query), queryFn: () => api.getDashboardBrain(query), enabled: !!list, staleTime: 30_000 })
  const title = list && BRAIN_LABEL[list] ? BRAIN_LABEL[list] : 'Brain'
  const back = (
    <Link to="/dashboard" data-testid="brain-history-back" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground max-md:min-h-11">
      <ArrowLeftIcon className="size-4" aria-hidden /> Back to the dashboard
    </Link>
  )
  const items = q.data?.items ?? []
  const unknown = !!q.data && q.data.numbers.find((n) => n.key === list)?.count == null
  return (
    <div data-testid="brain-history">
      {back}
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      {from && to && <p className="mt-1 text-sm text-muted-foreground">{fmt(from)} to {fmt(to)}{repos.length ? ` · ${repos.join(', ')}` : ' · all repos'}</p>}
      <div className="mt-5">
        {!list ? (
          <p className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground" data-testid="brain-history-none">Pick a number on the dashboard to see its list.</p>
        ) : q.isError ? (
          <LoadError title="Couldn’t load the list" error={q.error as Error} onRetry={() => void q.refetch()} retrying={q.isFetching} testId="brain-history-error" />
        ) : q.isPending ? (
          <Skeleton className="h-40 w-full" />
        ) : unknown ? (
          <p className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground" data-testid="brain-history-unrecorded">Not recorded for this time range.</p>
        ) : items.length === 0 ? (
          <p className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground" data-testid="brain-history-empty">Nothing in this list.</p>
        ) : (
          <>
            <p className="mb-2 text-sm text-muted-foreground" data-testid="brain-history-count">{items.length} {items.length === 1 ? 'row' : 'rows'}</p>
            <ul className="divide-y rounded-xl border bg-card">{items.map((i) => <Item key={`${i.id}|${i.at}`} item={i} />)}</ul>
          </>
        )}
      </div>
    </div>
  )
}
