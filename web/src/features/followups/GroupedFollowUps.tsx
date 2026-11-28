import { useCallback, useMemo, useState } from 'react'
import { CheckCheckIcon, ListOrderedIcon, Rows3Icon } from 'lucide-react'
import { useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import type { CreatedIssue, FixedFollowUp, FollowUp } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { BulkBar } from './BulkBar'
import { CreateTicketDialog, FixedDialog, MergeTicketDialog } from './Dialogs'
import { FilterBar } from './FilterBar'
import { FollowUpCard } from './FollowUpCard'
import {
  activeFilterCount, compareRank, filterItems, filtersFromParams, filtersToParams, groupByTicket, NO_FILTERS,
  rememberView, storedView, type Filters, type View,
} from './grouping'
import { TicketGroup } from './TicketGroup'
import { useFollowUpOps, useFollowUps } from './hooks'

/** Ticket groups drawn at first, and flat-list cards drawn at first; "Show more" adds the same again. */
const GROUP_PAGE = 15
const RANKED_PAGE = 50
const BATCH = 200  // the server's limit of ids per request

const message = (e: unknown) => (e instanceof Error ? e.message : String(e))

function created(c: CreatedIssue) {
  toast.success(`Created ticket #${c.number}${c.workflow ? ` in ${c.workflow} ${c.started ? 'Ready' : 'Backlog'}` : ''}`, c.url ? { action: { label: 'Open', onClick: () => window.open(c.url, '_blank', 'noopener') } } : undefined)
}

function ViewToggle({ view, onChange }: { view: View; onChange: (v: View) => void }) {
  const opt = (v: View, label: string, icon: React.ReactNode) => (
    <button
      type="button"
      aria-pressed={view === v}
      data-testid={`view-${v}`}
      onClick={() => onChange(v)}
      className={cn(
        'inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring max-md:h-10',
        view === v ? 'bg-background shadow-sm' : 'text-muted-foreground hover:text-foreground',
      )}
    >
      {icon}{label}
    </button>
  )
  return (
    <div role="group" aria-label="View" className="inline-flex rounded-lg bg-muted p-0.5">
      {opt('grouped', 'By ticket', <Rows3Icon className="size-4" />)}
      {opt('ranked', 'Ranked', <ListOrderedIcon className="size-4" />)}
    </div>
  )
}

export default function GroupedFollowUps() {
  const repo = useRepoId()
  const query = useFollowUps()
  const ops = useFollowUpOps()
  const [params, setParams] = useSearchParams()
  const viewParam = params.get('view')
  const explicit: View | null = viewParam === 'ranked' || viewParam === 'grouped' ? viewParam : null
  const view: View = explicit ?? storedView()
  const filters = useMemo(() => filtersFromParams(params), [params])
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set())
  const [locked, setLocked] = useState<ReadonlySet<number>>(new Set())
  const [groupLimit, setGroupLimit] = useState(GROUP_PAGE)
  const [rankedLimit, setRankedLimit] = useState(RANKED_PAGE)
  const [createFor, setCreateFor] = useState<FollowUp | null>(null)
  const [merging, setMerging] = useState(false)
  const [fixed, setFixed] = useState<{ items: FollowUp[]; found: FixedFollowUp[] } | null>(null)
  const [checking, setChecking] = useState(false)

  const all = query.data
  const visible = useMemo(() => filterItems(all ?? [], filters), [all, filters])
  const groups = useMemo(() => (view === 'grouped' ? groupByTicket(visible) : []), [view, visible])
  const ranked = useMemo(() => (view === 'ranked' ? [...visible].sort(compareRank) : []), [view, visible])
  const chosen = useMemo(() => visible.filter((i) => selected.has(i.id)), [visible, selected])

  const setFilters = (f: Filters) => {
    setParams(filtersToParams(f, explicit, params), { replace: true })
    setGroupLimit(GROUP_PAGE)
    setRankedLimit(RANKED_PAGE)
  }
  const setView = (v: View) => {
    rememberView(v)
    setParams(filtersToParams(filters, v, params), { replace: true })
  }

  /** Locks only the items the action touches, runs it, refreshes the list, then unlocks them. */
  const run = useCallback(async (ids: number[], task: () => Promise<void>, failed: string) => {
    setLocked((l) => new Set([...l, ...ids]))
    setSelected((s) => new Set([...s].filter((id) => !ids.includes(id))))
    try {
      await task()
    } catch (e) {
      toast.error(failed, { description: message(e) })
    } finally {
      await ops.refresh()
      setLocked((l) => new Set([...l].filter((id) => !ids.includes(id))))
    }
  }, [ops])

  const onSelect = useCallback((id: number, on: boolean) => {
    setSelected((s) => { const n = new Set(s); if (on) n.add(id); else n.delete(id); return n })
  }, [])
  const onSelectMany = useCallback((ids: number[], on: boolean) => {
    setSelected((s) => { const n = new Set(s); for (const id of ids) { if (on) n.add(id); else n.delete(id) } return n })
  }, [])
  const onClose = useCallback((item: FollowUp) => {
    void run([item.id], async () => { await ops.close(item.id); toast.success('Closed') }, 'Could not close it')
  }, [run, ops])
  const onCreate = useCallback((item: FollowUp) => setCreateFor(item), [])

  const closeSelected = () => {
    const ids = chosen.map((i) => i.id).filter((id) => !locked.has(id))
    if (ids.length === 0) return
    void run(ids, async () => { await ops.closeMany(ids); toast.success(`Closed ${ids.length}`) }, 'Could not close them')
  }

  const checkFixed = async () => {
    const scope = (chosen.length > 0 ? chosen : visible).filter((i) => !locked.has(i.id))
    if (scope.length === 0) return
    setChecking(true)
    try {
      const found: FixedFollowUp[] = []
      for (let i = 0; i < scope.length; i += BATCH) found.push(...await ops.checkFixed(scope.slice(i, i + BATCH).map((x) => x.id)))
      if (found.length === 0) toast.success(`None of the ${scope.length} items look fixed on the main branch`)
      else setFixed({ items: scope, found })
    } catch (e) {
      toast.error('Could not check the items', { description: message(e) })
    } finally {
      setChecking(false)
    }
  }

  const cardProps = { repo, onSelect, onClose, onCreate }
  const filtered = activeFilterCount(filters) > 0

  return (
    <div className="min-h-dvh max-md:pb-[calc(3.5rem+env(safe-area-inset-bottom))]">
      <SiteHeader />
      <main className="mx-auto max-w-4xl px-4 py-8 pb-28 sm:px-6 sm:py-10">
        <PageHeader title="Follow-ups" description="Nice-to-fix items the reviewers noted but did not block on. Open a ticket for one or several, or close them." />
        {query.isError ? (
          <LoadError title="Could not load the follow-ups" error={query.error} onRetry={() => void query.refetch()} retrying={query.isFetching} />
        ) : query.isPending ? (
          <div className="space-y-3" aria-busy="true" aria-label="Loading follow-ups">
            <Skeleton className="h-9 w-48 rounded-lg" />
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-36 w-full rounded-xl" />)}
          </div>
        ) : all!.length === 0 ? (
          <div data-testid="follow-ups-empty" className="flex flex-col items-center rounded-2xl border border-dashed px-6 py-14 text-center">
            <div className="mb-4 grid size-11 place-items-center rounded-full bg-muted text-muted-foreground"><CheckCheckIcon className="size-5" /></div>
            <h2 className="text-base font-semibold">Nothing pending</h2>
            <p className="mt-1 max-w-sm text-sm text-muted-foreground">Items a reviewer marks as nice to fix show up here.</p>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-3">
              <ViewToggle view={view} onChange={setView} />
              <span className="text-sm text-muted-foreground" data-testid="follow-ups-count" aria-live="polite">
                {visible.length === all!.length ? `${all!.length} pending` : `${visible.length} of ${all!.length}`}
              </span>
              <Button type="button" variant="outline" size="sm" className="ml-auto max-md:h-11" disabled={checking || visible.length === 0} onClick={() => void checkFixed()} data-testid="check-fixed">
                <CheckCheckIcon /> {checking ? 'Checking…' : 'Find already-fixed'}
              </Button>
            </div>
            <FilterBar items={all!} filters={filters} onChange={setFilters} />
            {visible.length === 0 ? (
              <div data-testid="follow-ups-no-match" className="flex flex-col items-center rounded-2xl border border-dashed px-6 py-12 text-center">
                <h2 className="text-base font-semibold">No item matches the filters</h2>
                {filtered && <Button type="button" variant="outline" className="mt-3 max-md:h-11" onClick={() => setFilters(NO_FILTERS)}>Clear filters</Button>}
              </div>
            ) : view === 'grouped' ? (
              <div className="space-y-3" data-testid="follow-ups-grouped">
                {groups.slice(0, groupLimit).map((g) => (
                  <TicketGroup key={g.ticket} group={g} selected={selected} locked={locked} onSelectMany={onSelectMany} {...cardProps} />
                ))}
                {groups.length > groupLimit && (
                  <Button type="button" variant="outline" className="w-full max-md:h-11" data-testid="groups-show-more" onClick={() => setGroupLimit((n) => n + GROUP_PAGE)}>
                    Show {Math.min(GROUP_PAGE, groups.length - groupLimit)} more tickets ({groups.length - groupLimit} left)
                  </Button>
                )}
              </div>
            ) : (
              <div data-testid="follow-ups-ranked" className="space-y-3">
                <ul className="space-y-2">
                  {ranked.slice(0, rankedLimit).map((it) => (
                    <FollowUpCard key={it.id} item={it} selected={selected.has(it.id)} locked={locked.has(it.id)} showTicket {...cardProps} />
                  ))}
                </ul>
                {ranked.length > rankedLimit && (
                  <Button type="button" variant="outline" className="w-full max-md:h-11" data-testid="ranked-show-more" onClick={() => setRankedLimit((n) => n + RANKED_PAGE)}>
                    Show more ({ranked.length - rankedLimit} left)
                  </Button>
                )}
              </div>
            )}
          </div>
        )}
      </main>
      {chosen.length > 0 && (
        <BulkBar count={chosen.length} checking={checking} onClose={closeSelected} onMerge={() => setMerging(true)} onFixed={() => void checkFixed()} onClear={() => setSelected(new Set())} />
      )}
      {createFor && (
        <CreateTicketDialog
          item={createFor}
          onCancel={() => setCreateFor(null)}
          onCreate={(workflow) => {
            const item = createFor
            setCreateFor(null)
            void run([item.id], async () => created(await ops.ticket(item.id, workflow)), 'Could not create the ticket')
          }}
        />
      )}
      {merging && (
        <MergeTicketDialog
          items={chosen}
          onCancel={() => setMerging(false)}
          onCreate={({ title, body, workflow }) => {
            const ids = chosen.map((i) => i.id).filter((id) => !locked.has(id))
            setMerging(false)
            void run(ids, async () => created(await ops.ticketFromMany({ ids, title, body, workflow })), 'Could not create the ticket')
          }}
        />
      )}
      {fixed && (
        <FixedDialog
          items={fixed.items}
          fixed={fixed.found}
          onCancel={() => setFixed(null)}
          onConfirm={(ids) => {
            setFixed(null)
            void run(ids, async () => { await ops.closeMany(ids); toast.success(`Closed ${ids.length} already fixed`) }, 'Could not close them')
          }}
        />
      )}
    </div>
  )
}
