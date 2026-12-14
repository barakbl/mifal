import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router'
import { ArrowLeftIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import type { SurfaceDetail, SurfaceKind, SurfaceStatus } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useNetSurface } from './hooks'
import { NetNav } from './NetNav'
import { META, StatusChip } from './StatusChip'
import { SurfaceDetailSheet } from './SurfaceDetailSheet'

const STATUSES: SurfaceStatus[] = ['covered', 'weak', 'missing']
const KIND_LABEL: Record<SurfaceKind, string> = {
  http_route: 'HTTP routes', cli_command: 'CLI commands', web_page: 'Web pages', web_action: 'Web actions',
  tui_key: 'TUI keys', file_or_db_write: 'Writes', outside_call: 'Outside calls',
}

function Filter<T extends string>({ label, value, options, onChange, testId }: {
  label: string; value: T | 'all'; options: [T | 'all', string][]; onChange: (v: T | 'all') => void; testId: string
}) {
  return (
    <div role="group" aria-label={label} data-testid={testId} className="flex flex-wrap gap-1.5">
      {options.map(([v, text]) => (
        <button
          key={v} type="button" aria-pressed={value === v} data-testid={`${testId}-${v}`} onClick={() => onChange(v)}
          className={cn('min-h-11 rounded-full border px-3 text-xs font-medium md:min-h-8', value === v ? 'border-foreground/30 bg-foreground text-background' : 'bg-card text-muted-foreground hover:bg-muted')}
        >{text}</button>
      ))}
    </div>
  )
}

/** `/r/:repo/net/:issue/surface`: every surface item of the net, grouped by area, one cell per item (R14 to R16, R30). */
export default function SurfaceMapPage() {
  const repo = useRepoId()
  const issue = Number(useParams().issue)
  const { data, error, refetch, isFetching } = useNetSurface(issue)
  const [status, setStatus] = useState<SurfaceStatus | 'all'>('all')
  const [kind, setKind] = useState<SurfaceKind | 'all'>('all')
  const [open, setOpen] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [peek, setPeek] = useState<SurfaceDetail | null>(null)
  usePageTitle([`Surface map #${issue}`, repo])
  const items = useMemo(() => data?.items ?? [], [data])
  const counts = useMemo(() => Object.fromEntries(STATUSES.map((s) => [s, items.filter((i) => i.status === s).length])) as Record<SurfaceStatus, number>, [items])
  const kinds = useMemo(() => [...new Set(items.map((i) => i.kind))].sort(), [items])
  const areas = useMemo(() => {
    const q = query.trim().toLowerCase()
    const out = new Map<string, SurfaceDetail[]>()
    for (const i of items) {
      if ((status !== 'all' && i.status !== status) || (kind !== 'all' && i.kind !== kind)) continue
      if (q && !i.name.toLowerCase().includes(q) && !i.id.toLowerCase().includes(q)) continue
      out.set(i.area, [...(out.get(i.area) ?? []), i])
    }
    return [...out.entries()].sort(([a], [b]) => a.localeCompare(b))
  }, [items, status, kind, query])
  const shown = areas.reduce((n, [, xs]) => n + xs.length, 0)
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 sm:py-10">
        <NetNav issue={issue} />
        <PageHeader title={`Surface map · safety net #${issue}`} description="Every surface of the repo and how well the scenarios cover it.">
          <Button variant="outline" className="max-md:h-11" nativeButton={false} data-testid="surface-back" render={<Link to={repoPath(repo, `/net/${issue}`)} />}><ArrowLeftIcon /> Back to the net</Button>
        </PageHeader>
        {error ? <LoadError title="Could not load the surface map" error={error} onRetry={() => void refetch()} retrying={isFetching} testId="net-error" />
          : !data ? <Skeleton className="h-64 w-full rounded-2xl" />
          : items.length === 0 ? <p className="rounded-2xl border border-dashed p-8 text-center text-sm text-muted-foreground" data-testid="surface-empty">No surface items were found.</p>
          : (
            <div className="grid gap-4" data-testid="surface-map">
              <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm" data-testid="surface-legend">
                {STATUSES.map((s) => <li key={s} className="inline-flex items-center gap-1.5"><StatusChip status={s} /><span className="tabular-nums">{counts[s]}</span></li>)}
                <li className="text-muted-foreground">{items.length} items</li>
              </ul>
              <Filter label="Status" value={status} onChange={setStatus} testId="filter-status" options={[['all', 'All'], ...STATUSES.map((s): [SurfaceStatus, string] => [s, META[s].label])]} />
              <Filter label="Kind" value={kind} onChange={setKind} testId="filter-kind" options={[['all', 'All kinds'], ...kinds.map((k): [SurfaceKind, string] => [k, KIND_LABEL[k]])]} />
              <Input type="search" aria-label="Search by name" data-testid="surface-search" placeholder="Search by name" value={query} onChange={(e) => setQuery(e.target.value)} className="max-md:h-11" />
              <p role="status" data-testid="surface-peek" className="min-h-5 break-all text-sm">
                {peek ? <><span className="font-medium">{peek.name}</span> <span className="text-muted-foreground">· {META[peek.status].label}</span></> : <span className="text-muted-foreground">Tap or focus a square to see its name.</span>}
              </p>
              {shown === 0 && <p className="rounded-2xl border border-dashed p-6 text-center text-sm text-muted-foreground" data-testid="surface-none">No item matches these filters.</p>}
              {areas.map(([area, xs]) => (
                <section key={area} className="rounded-2xl border bg-card p-4" data-testid={`area-${area}`}>
                  <h2 className="mb-3 flex justify-between gap-2 text-sm font-semibold break-all"><span>{area}</span><span className="font-normal text-muted-foreground tabular-nums">{xs.length}</span></h2>
                  <div className="grid grid-cols-[repeat(auto-fill,minmax(2.75rem,1fr))] gap-1.5">
                    {xs.map((i) => {
                      const m = META[i.status]
                      return (
                        <button
                          key={i.id} type="button" data-testid={`surface-cell-${i.id}`} data-status={i.status} aria-label={`${i.name}, ${m.label}`}
                          onClick={() => { setPeek(i); setOpen(i.id) }} onFocus={() => setPeek(i)} onMouseEnter={() => setPeek(i)}
                          className={cn('grid aspect-square min-h-11 place-items-center rounded-lg ring-1 ring-inset hover:brightness-95 focus-visible:ring-2 focus-visible:ring-ring', m.cell)}
                        ><m.icon className="size-4" aria-hidden /></button>
                      )
                    })}
                  </div>
                </section>
              ))}
            </div>
          )}
        <SurfaceDetailSheet item={items.find((i) => i.id === open) ?? null} onClose={() => setOpen(null)} />
      </main>
    </div>
  )
}
