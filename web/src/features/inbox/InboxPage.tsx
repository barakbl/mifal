import { useMemo } from 'react'
import { InboxIcon, RotateCwIcon, TriangleAlertIcon } from 'lucide-react'
import { useSearchParams } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { usePageTitle } from '@/hooks/use-page-title'
import type { AttentionKind } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { InboxList } from './InboxList'
import { applyFilters, KIND_LABEL, KINDS, parseFilters, serializeFilters, sortAttention, type InboxFilters } from './lib'
import { useAttention } from './useAttention'

const CHIP = 'inline-flex min-h-8 items-center gap-1.5 rounded-full px-3 text-xs font-medium ring-1 ring-inset outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-10'

function Chip({ pressed, onClick, testid, children }: { pressed: boolean; onClick: () => void; testid: string; children: React.ReactNode }) {
  return (
    <button
      type="button"
      data-testid={testid}
      aria-pressed={pressed}
      onClick={onClick}
      className={cn(CHIP, pressed ? 'bg-foreground text-background ring-foreground' : 'bg-card text-foreground ring-border hover:bg-muted')}
    >
      {children}
    </button>
  )
}

function toggle<T>(list: T[], v: T): T[] {
  return list.includes(v) ? list.filter((x) => x !== v) : [...list, v]
}

export default function InboxPage() {
  usePageTitle(['Inbox'])
  const [params, setParams] = useSearchParams()
  const filters = useMemo(() => parseFilters(params), [params])
  const q = useAttention()
  const all = useMemo(() => sortAttention(q.data?.items ?? []), [q.data])
  const items = useMemo(() => applyFilters(all, filters), [all, filters])
  const total = q.data?.counts.total ?? 0

  const setFilters = (f: InboxFilters) => setParams(serializeFilters(f), { replace: true })
  const repos = useMemo(() => {
    const m = new Map<string, string>()
    for (const i of all) m.set(i.repo, i.repo_name)
    for (const id of filters.repos) if (!m.has(id)) m.set(id, id)
    return [...m]
  }, [all, filters.repos])
  const kinds = KINDS.filter((k: AttentionKind) => all.some((i) => i.kind === k) || filters.kinds.includes(k))
  const filtered = filters.repos.length > 0 || filters.kinds.length > 0

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6 sm:py-10">
        <div className="mb-5">
          <h1 className="text-2xl font-semibold tracking-tight">Inbox</h1>
          <p data-testid="inbox-count" className="mt-1 text-sm text-muted-foreground">
            {q.isSuccess ? (total === 0 ? 'Everything is moving.' : `${total} ${total === 1 ? 'thing needs' : 'things need'} you, across all repos.`) : 'Everything that needs you, across all repos.'}
          </p>
        </div>

        {q.isPending ? (
          <div data-testid="inbox-loading" className="flex flex-col gap-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-24 rounded-xl" />)}</div>
        ) : q.isError ? (
          <div role="alert" data-testid="inbox-error-state" className="flex flex-col items-center rounded-2xl border bg-card px-6 py-14 text-center">
            <div className="mb-4 grid size-11 place-items-center rounded-full bg-destructive/10 text-destructive"><TriangleAlertIcon className="size-5" /></div>
            <h2 className="text-base font-semibold">Couldn’t load the inbox</h2>
            <p className="mt-1 max-w-sm text-sm text-muted-foreground">{(q.error as Error).message || 'The server did not respond.'}</p>
            <Button variant="outline" className="mt-5 max-md:h-11" onClick={() => void q.refetch()} disabled={q.isFetching}>
              <RotateCwIcon className={q.isFetching ? 'animate-spin' : ''} /> Retry
            </Button>
          </div>
        ) : (
          <>
            {(repos.length > 1 || kinds.length > 1 || filtered) && (
              <div data-testid="inbox-filters" className="mb-4 flex flex-col gap-2">
                {repos.length > 1 || filters.repos.length > 0 ? (
                  <div role="group" aria-label="Filter by repo" className="flex flex-wrap gap-1.5">
                    {repos.map(([id, name]) => (
                      <Chip key={id} testid="filter-repo" pressed={filters.repos.includes(id)} onClick={() => setFilters({ ...filters, repos: toggle(filters.repos, id) })}>{name}</Chip>
                    ))}
                  </div>
                ) : null}
                <div role="group" aria-label="Filter by kind" className="flex flex-wrap gap-1.5">
                  {kinds.map((k) => (
                    <Chip key={k} testid="filter-kind" pressed={filters.kinds.includes(k)} onClick={() => setFilters({ ...filters, kinds: toggle(filters.kinds, k) })}>{KIND_LABEL[k]}</Chip>
                  ))}
                </div>
              </div>
            )}
            {items.length === 0 ? (
              <div data-testid="inbox-empty" className="flex flex-col items-center rounded-2xl border border-dashed px-6 py-14 text-center">
                <div className="mb-4 grid size-11 place-items-center rounded-full bg-muted text-muted-foreground"><InboxIcon className="size-5" aria-hidden /></div>
                <h2 className="text-base font-semibold">{all.length === 0 ? 'Nothing needs you.' : 'Nothing matches these filters.'}</h2>
                {all.length > 0 && filtered && (
                  <Button variant="outline" className="mt-4 max-md:h-11" data-testid="filters-clear" onClick={() => setFilters({ repos: [], kinds: [] })}>Clear filters</Button>
                )}
              </div>
            ) : (
              <InboxList items={items} />
            )}
          </>
        )}
      </main>
    </div>
  )
}
