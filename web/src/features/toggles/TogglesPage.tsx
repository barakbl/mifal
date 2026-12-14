import { Hint } from '@/components/hint'
import { useEffect, useMemo, useState } from 'react'
import { AlertTriangleIcon, HistoryIcon, RotateCwIcon, ToggleRightIcon, TrashIcon } from 'lucide-react'
import { toast } from 'sonner'
import { SiteHeader } from '@/components/site-header'
import { TAB_BAR_PAD } from '@/components/mobile-tab-bar'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { relativeTime } from '@/features/workflows/format'
import { useIsMobile } from '@/hooks/use-mobile'
import type { FeatureToggle, ServiceToggles, ToggleState, ToggleView } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { HistoryDrawer } from './HistoryDrawer'
import { useCleanupTicket, useDeleteFeature, useMarkFeaturesSeen, useSetToggle, useToggles } from './hooks'
import { age, cleanupDue, MIFAL_GITHUB, MIFAL_NAME, MIFAL_REPO, MIFAL_STATES, STATES } from './lib'
import { StateSwitch } from './StateSwitch'
import { TestersPanel } from './TestersPanel'
import { useFeatures } from './useFeature'
import { usePageTitle } from '@/hooks/use-page-title'

interface Row { service: ServiceToggles; toggle: ToggleView | FeatureToggle }

/** The pseudo-service of mifal's own toggles: same rows, switch, history and cleanup as a service. */
const MIFAL_SERVICE: ServiceToggles = { repo: MIFAL_REPO, name: MIFAL_NAME, reachable: true, error: null, toggles: [], testers: [], machine_ip: null }
const isMifal = (row: Row) => row.service.repo === MIFAL_REPO
const removedFromCode = (row: Row) => 'declared' in row.toggle && !row.toggle.declared
interface Pending { row: Row; to: ToggleState }

const SELECT_CLS = 'h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11'

function Skeletons() {
  return (
    <div className="space-y-2" aria-busy="true" aria-label="Loading toggles" data-testid="toggles-loading">
      {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14 w-full" />)}
    </div>
  )
}

function Empty() {
  return (
    <div data-testid="toggles-empty" className="flex flex-col items-center rounded-xl border border-dashed bg-card/50 px-6 py-14 text-center">
      <div aria-hidden className="mb-3 grid size-10 place-items-center rounded-full bg-muted text-muted-foreground"><ToggleRightIcon className="size-5" /></div>
      <h3 className="text-sm font-semibold">No services with a prod yet</h3>
      <p className="mt-1 max-w-md text-sm text-balance text-muted-foreground">
        A repo shows up here once it has a prod config with a toggles section (its <code className="font-mono text-xs">prod/prod.yaml</code> under the repo&apos;s mifal folder).
        See docs/toggles.md for the contract and the FastAPI reference module.
      </p>
    </div>
  )
}

function Unreachable({ service, onRetry, retrying }: { service: ServiceToggles; onRetry: () => void; retrying: boolean }) {
  return (
    <div role="alert" data-testid={`service-unreachable-${service.repo}`} className="flex flex-wrap items-center gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3">
      <AlertTriangleIcon className="size-4 shrink-0 text-amber-600 dark:text-amber-300" aria-hidden />
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-medium">{service.name} is unreachable</p>
        <p className="break-words text-xs text-muted-foreground">{service.error ?? 'No answer from the service.'}</p>
        <p data-testid={`service-unreachable-orphans-${service.repo}`} className="text-xs text-muted-foreground">Its orphan smoke tests can’t be listed while it is down.</p>
      </div>
      <Button type="button" variant="outline" size="sm" className="max-md:h-11" onClick={onRetry} disabled={retrying}>
        <RotateCwIcon className={retrying ? 'animate-spin' : ''} /> Retry
      </Button>
    </div>
  )
}

function Refs({ t, own = false }: { t: ToggleView; own?: boolean }) {
  if (t.ticket === null && t.pr === null) return <span className="text-muted-foreground">–</span>
  return (
    <span className="inline-flex flex-wrap gap-1.5 font-mono text-xs">
      {t.ticket !== null && (own
        ? <a data-testid="toggle-ticket" aria-label={`Ticket #${t.ticket}`} href={`${MIFAL_GITHUB}/issues/${t.ticket}`} target="_blank" rel="noreferrer" className="underline underline-offset-4 hover:text-brand max-md:inline-block max-md:py-2">#{t.ticket}</a>
        : <Hint text={"Ticket"}><span data-testid="toggle-ticket">#{t.ticket}</span></Hint>)}
      {t.pr !== null && (own
        ? <a data-testid="toggle-pr" href={`${MIFAL_GITHUB}/pull/${t.pr}`} target="_blank" rel="noreferrer" className="text-muted-foreground underline underline-offset-4 hover:text-brand max-md:inline-block max-md:py-2">PR #{t.pr}</a>
        : <Hint text={"Pull request"}><span data-testid="toggle-pr" className="text-muted-foreground">PR #{t.pr}</span></Hint>)}
    </span>
  )
}

function Meta({ t }: { t: ToggleView }) {
  return (
    <span className="text-xs text-muted-foreground">
      {t.changed_by || 'unknown'} · <Hint text={t.changed_at}><time dateTime={t.changed_at}>{relativeTime(t.changed_at) || '–'}</time></Hint>
    </span>
  )
}

interface Actions {
  busy: string | null
  onChange: (row: Row, to: ToggleState) => void
  onHistory: (row: Row) => void
  onCleanup: (row: Row) => void
  cleaning: string | null
  tickets: Record<string, { number: number; url: string }>
  onDelete: (row: Row) => void
  deleting: string | null
  /** toggles that arrived since the page was last opened (mifal's own) */
  fresh: string[]
}

function RowActions({ row, a }: { row: Row; a: Actions }) {
  const id = `${row.service.repo}-${row.toggle.name}`
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <Button type="button" variant="ghost" size="sm" data-testid={`toggle-history-${id}`} className="max-md:h-11" onClick={() => a.onHistory(row)}>
        <HistoryIcon /> History
      </Button>
      {removedFromCode(row) && (
        <Hint text="The code no longer declares this toggle: delete it" focusable={false}><Button
          type="button" variant="outline" size="sm" data-testid={`toggle-delete-${id}`} className="max-md:h-11"
          disabled={a.deleting === row.toggle.name} onClick={() => a.onDelete(row)}
        >
          <TrashIcon /> {a.deleting === row.toggle.name ? 'Deleting…' : 'Delete'}
        </Button></Hint>
      )}
      {a.tickets[id] ? (
        <a
          href={a.tickets[id].url} target="_blank" rel="noreferrer" data-testid={`toggle-cleanup-ticket-${id}`}
          className="inline-flex items-center gap-1 rounded-lg px-2.5 text-sm font-medium underline underline-offset-4 hover:text-brand max-md:min-h-11"
        >
          Cleanup ticket #{a.tickets[id].number}
        </a>
      ) : cleanupDue(row.toggle) && (
        <Hint text="On for 14 days or more: open a ticket that removes the toggle and the old code path" focusable={false}><Button
          type="button" variant="outline" size="sm" data-testid={`toggle-cleanup-${id}`} className="max-md:h-11"
          disabled={a.cleaning === id} onClick={() => a.onCleanup(row)}
        >
          <TrashIcon /> {a.cleaning === id ? 'Creating…' : 'Create cleanup ticket'}
        </Button></Hint>
      )}
    </span>
  )
}

function Badges({ row, a }: { row: Row; a: Actions }) {
  return (
    <>
      {a.fresh.includes(row.toggle.name) && isMifal(row) && (
        <span data-testid="toggle-new-badge" className="ml-2 rounded-full bg-brand/15 px-1.5 py-0.5 align-middle text-[10px] font-semibold text-brand">New</span>
      )}
      {removedFromCode(row) && (
        <span data-testid="toggle-removed-badge" className="ml-2 rounded-full bg-amber-500/15 px-1.5 py-0.5 align-middle text-[10px] font-semibold text-amber-800 dark:text-amber-200">Removed from code</span>
      )}
    </>
  )
}

const switchStates = (row: Row) => (isMifal(row) ? MIFAL_STATES : undefined)

function Table({ rows, a, own = false }: { rows: Row[]; a: Actions; own?: boolean }) {
  const cols = ['Service', 'Toggle', 'State', 'Ticket / PR', 'Age', 'Last change', ''].filter((h) => !(own && h === 'Service'))
  return (
    <div data-testid={own ? 'features-list' : 'toggles-list'} className="overflow-x-auto rounded-xl border bg-card">
      <table className="w-full text-left text-sm">
        <thead className="border-b bg-muted/40 text-xs text-muted-foreground">
          <tr>
            {cols.map((h, i) => <th key={i} scope="col" className={cn('px-3 py-2 font-medium', (h === 'Ticket / PR' || h === 'Age') && 'max-lg:hidden')}>{h}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y">
          {rows.map((row) => {
            const id = `${row.service.repo}-${row.toggle.name}`
            return (
              <tr key={id} id={isMifal(row) ? row.toggle.name : undefined} data-testid={own ? 'feature-row' : 'toggle-row'} className="scroll-mt-20 align-middle">
                {!own && <td className="px-3 py-2.5 text-muted-foreground">{row.service.name}</td>}
                <td className="max-w-72 px-3 py-2.5">
                  <p className="font-mono text-[13px] font-medium">{row.toggle.name}<Badges row={row} a={a} /></p>
                  {row.toggle.description && <p className="line-clamp-2 text-xs text-muted-foreground"><Hint text={row.toggle.description}>{row.toggle.description}</Hint></p>}
                </td>
                <td className="px-3 py-2.5">
                  <StateSwitch id={id} label={row.toggle.name} value={row.toggle.state} states={switchStates(row)} disabled={a.busy === id} onChange={(s) => a.onChange(row, s)} />
                </td>
                <td className="px-3 py-2.5 max-lg:hidden"><Refs t={row.toggle} own={isMifal(row)} /></td>
                <td className="px-3 py-2.5 tabular-nums text-muted-foreground max-lg:hidden"><Hint text={row.toggle.created_at}>{age(row.toggle.created_at)}</Hint></td>
                <td className="px-3 py-2.5"><Meta t={row.toggle} /></td>
                <td className="px-3 py-2.5 text-right"><RowActions row={row} a={a} /></td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Cards({ rows, a, own = false }: { rows: Row[]; a: Actions; own?: boolean }) {
  return (
    <ul data-testid={own ? 'features-list' : 'toggles-list'} className="space-y-3">
      {rows.map((row) => {
        const id = `${row.service.repo}-${row.toggle.name}`
        return (
          <li key={id} id={isMifal(row) ? row.toggle.name : undefined} data-testid={own ? 'feature-row' : 'toggle-row'} className="scroll-mt-20 rounded-xl border bg-card p-3.5">
            {!own && <p className="text-xs text-muted-foreground">{row.service.name}</p>}
            <p className="font-mono text-sm font-medium break-all">{row.toggle.name}<Badges row={row} a={a} /></p>
            {row.toggle.description && <p className="mt-0.5 text-xs text-muted-foreground">{row.toggle.description}</p>}
            <StateSwitch id={id} label={row.toggle.name} value={row.toggle.state} states={switchStates(row)} disabled={a.busy === id} className="mt-3 max-md:flex max-md:w-full" onChange={(s) => a.onChange(row, s)} />
            <div className="mt-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <Refs t={row.toggle} own={isMifal(row)} />
              <span className="text-xs text-muted-foreground">age {age(row.toggle.created_at)}</span>
            </div>
            <div className="mt-1"><Meta t={row.toggle} /></div>
            <div className="mt-2"><RowActions row={row} a={a} /></div>
          </li>
        )
      })}
    </ul>
  )
}

/** The first section: mifal's own toggles (docs/toggles.md, "mifal's own toggles"). Always there, whatever the services say. */
function MifalSection({ a, mobile, fresh }: { a: Actions; mobile: boolean; fresh: string[] }) {
  const q = useFeatures()
  const rows = useMemo<Row[]>(() => (q.data?.toggles ?? []).map((toggle) => ({ service: MIFAL_SERVICE, toggle })), [q.data])
  const added = rows.filter((r) => fresh.includes(r.toggle.name))
  return (
    <section aria-labelledby="mifal-toggles-title" data-testid="toggles-mifal" className="mb-10 space-y-3">
      <div>
        <h2 id="mifal-toggles-title" className="text-base font-semibold">{MIFAL_NAME}</h2>
        <p className="text-sm text-muted-foreground">mifal&apos;s own features. They ship Off; one machine, so On means On for everyone.</p>
      </div>
      {added.length > 0 && (
        <div data-testid="toggles-new" className="rounded-xl border border-brand/30 bg-brand/5 px-4 py-3">
          <h3 className="text-sm font-semibold">New</h3>
          <ul className="mt-1 space-y-0.5 text-sm">
            {added.map((r) => (
              <li key={r.toggle.name}>
                <a href={`#${r.toggle.name}`} className="font-mono text-[13px] underline underline-offset-4 hover:text-brand touch-target-inline">{r.toggle.name}</a>
                {r.toggle.description && <span className="text-muted-foreground"> · {r.toggle.description}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {q.isPending ? (
        <Skeletons />
      ) : q.isError ? (
        <LoadError title="Couldn’t load mifal’s toggles" error={q.error as Error} onRetry={() => void q.refetch()} retrying={q.isFetching} testId="features-error" />
      ) : rows.length === 0 ? (
        <p data-testid="features-none" className="rounded-xl border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">No toggles declared in features.py yet.</p>
      ) : mobile ? <Cards rows={rows} a={a} own /> : <Table rows={rows} a={a} own />}
    </section>
  )
}

function OrphanSpecs({ service, a }: { service: ServiceToggles; a: Actions }) {
  const orphans = service.orphan_specs ?? []
  const days = service.cleanup_after_days ?? 14
  if (orphans.length === 0) return null
  return (
    <section data-testid={`orphan-specs-${service.repo}`} className="rounded-xl border bg-card p-3.5" aria-label={`Orphan smoke tests of ${service.name}`}>
      <h3 className="text-sm font-semibold">Orphan smoke tests · {service.name}</h3>
      <p className="mt-0.5 text-xs text-muted-foreground">Ticket specs whose toggle is gone or has been On for more than {days} days. Move each into a flow or delete it.</p>
      <ul className="mt-2 divide-y">
        {orphans.map((o) => {
          const toggle = o.toggle ? service.toggles.find((t) => t.name === o.toggle) : undefined
          const row = toggle ? { service, toggle } : null
          const id = toggle ? `${service.repo}-${toggle.name}` : ''
          return (
            <li key={o.ticket} data-testid="orphan-spec" className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2">
              <span className="min-w-0 text-sm">
                <span className="font-mono text-[13px] break-all">smoke/tickets/{o.ticket}.spec.ts</span>
                <span className="block text-xs text-muted-foreground">{o.reason === 'no-toggle' ? 'The toggle is gone' : `Toggle ${o.toggle} has been On for more than ${days} days`}</span>
                {o.reason === 'no-toggle' && <span data-testid="orphan-no-toggle-hint" className="block text-xs text-muted-foreground">Move it into smoke/flows/ or delete it.</span>}
              </span>
              {row && (a.tickets[id] ? (
                <a
                  href={a.tickets[id].url} target="_blank" rel="noreferrer" data-testid={`orphan-ticket-${service.repo}-${o.ticket}`}
                  className="inline-flex items-center gap-1 rounded-lg px-2.5 text-sm font-medium underline underline-offset-4 hover:text-brand max-md:min-h-11"
                >
                  Cleanup ticket #{a.tickets[id].number}
                </a>
              ) : (
                <Button
                  type="button" variant="outline" size="sm" data-testid={`orphan-cleanup-${service.repo}-${o.ticket}`} className="max-md:h-11"
                  disabled={a.cleaning === id} onClick={() => a.onCleanup(row)}
                >
                  <TrashIcon /> {a.cleaning === id ? 'Creating…' : 'Create cleanup ticket'}
                </Button>
              ))}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

export default function TogglesPage() {
  usePageTitle(['Feature toggles'])
  const query = useToggles()
  const set = useSetToggle()
  const cleanup = useCleanupTicket()
  const mobile = useIsMobile()
  const [repoFilter, setRepoFilter] = useState('')
  const [stateFilter, setStateFilter] = useState<ToggleState | ''>('')
  const [pending, setPending] = useState<Pending | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [cleaning, setCleaning] = useState<string | null>(null)
  const [tickets, setTickets] = useState<Record<string, { number: number; url: string }>>({})
  const [deleting, setDeleting] = useState<string | null>(null)
  const [confirmingDelete, setConfirmingDelete] = useState<Row | null>(null)
  const [history, setHistory] = useState<{ repo: string; service: string; name: string } | null>(null)
  const features = useFeatures()
  const markSeen = useMarkFeaturesSeen()
  const deleteFeature = useDeleteFeature()
  // the "New" list is what was new when the page opened; opening the page marks it seen (clears the nav dot)
  const [fresh, setFresh] = useState<string[] | null>(null)
  useEffect(() => {
    if (fresh !== null || !features.data) return
    setFresh(features.data.new)
    if (features.data.new.length > 0) markSeen.mutate()
  }, [fresh, features.data, markSeen])
  // /toggles#<name>: scroll to the toggle once its row exists
  const hash = typeof window === 'undefined' ? '' : decodeURIComponent(window.location.hash.slice(1))
  const loaded = !!features.data
  useEffect(() => {
    if (hash && loaded) document.getElementById(hash)?.scrollIntoView?.({ block: 'center' })
  }, [hash, loaded])

  const services = useMemo(() => query.data?.services ?? [], [query.data])
  const rows = useMemo<Row[]>(
    () => services
      .filter((s) => !repoFilter || s.repo === repoFilter)
      .flatMap((service) => service.toggles.map((toggle) => ({ service, toggle })))
      .filter((r) => !stateFilter || r.toggle.state === stateFilter),
    [services, repoFilter, stateFilter],
  )
  const unreachable = services.filter((s) => !s.reachable && (!repoFilter || s.repo === repoFilter))
  const total = services.reduce((n, s) => n + s.toggles.length, 0)
  const orphanServices = services.filter((s) => s.reachable && (!repoFilter || s.repo === repoFilter))
  const orphanCount = orphanServices.reduce((n, s) => n + (s.orphan_specs?.length ?? 0), 0)

  const apply = (row: Row, to: ToggleState) => {
    const id = `${row.service.repo}-${row.toggle.name}`
    setBusy(id)
    set.mutate(
      { repo: row.service.repo, name: row.toggle.name, state: to },
      {
        onSuccess: () => toast.success(`${row.toggle.name} is now ${STATES.find((s) => s.value === to)?.label}`, { description: row.service.name }),
        onError: (e) => toast.error(`Could not change ${row.toggle.name}`, { description: (e as Error).message }),
        onSettled: () => setBusy(null),
      },
    )
  }
  // mifal's own toggles apply at once (one machine, nobody else is affected); a service's live toggle asks first
  const onChange = (row: Row, to: ToggleState) => (to === 'testers' || isMifal(row) ? apply(row, to) : setPending({ row, to }))
  const confirmDelete = (row: Row) => {
    setDeleting(row.toggle.name)
    deleteFeature.mutate(row.toggle.name, {
      onSettled: () => setDeleting(null),
      onSuccess: () => toast.success(`Deleted ${row.toggle.name}`),
      onError: (e) => toast.error(`Could not delete ${row.toggle.name}`, { description: (e as Error).message }),
    })
  }
  const onCleanup = (row: Row) => {
    const id = `${row.service.repo}-${row.toggle.name}`
    setCleaning(id)
    cleanup.mutate(
      { repo: row.service.repo, name: row.toggle.name },
      {
        onSuccess: (t) => {
          setTickets((prev) => ({ ...prev, [id]: { number: t.number, url: t.url } }))
          toast.success(`Created ticket #${t.number}`, { description: row.toggle.name, action: { label: 'Open', onClick: () => window.open(t.url, '_blank', 'noopener') } })
        },
        onError: (e) => toast.error('Could not create the ticket', { description: (e as Error).message }),
        onSettled: () => setCleaning(null),
      },
    )
  }
  const actions: Actions = {
    busy, cleaning, tickets, onChange, onCleanup, onDelete: setConfirmingDelete, deleting, fresh: fresh ?? [],
    onHistory: (row) => setHistory({ repo: row.service.repo, service: row.service.name, name: row.toggle.name }),
  }
  const filtered = repoFilter !== '' || stateFilter !== ''

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className={cn('mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10', TAB_BAR_PAD)}>
        <PageHeader title="Toggles" description="mifal's own feature toggles, then those of every service with a prod. Changes to a service apply to the live service right away.">
          <Button type="button" variant="outline" className="max-md:h-11" data-testid="toggles-refresh" onClick={() => { void query.refetch(); void features.refetch() }} disabled={query.isFetching || features.isFetching}>
            <RotateCwIcon className={query.isFetching || features.isFetching ? 'animate-spin' : ''} /> Refresh
          </Button>
        </PageHeader>
        <MifalSection a={actions} mobile={mobile} fresh={fresh ?? []} />
        <h2 className="mb-3 text-base font-semibold">Services</h2>
        {query.isPending ? (
          <Skeletons />
        ) : query.isError ? (
          <LoadError title="Couldn’t load the toggles" error={query.error as Error} onRetry={() => void query.refetch()} retrying={query.isFetching} testId="toggles-error" />
        ) : services.length === 0 ? (
          <Empty />
        ) : (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center gap-2">
              <select aria-label="Service" value={repoFilter} data-testid="toggles-filter-service" onChange={(e) => setRepoFilter(e.target.value)} className={SELECT_CLS}>
                <option value="">All services</option>
                {services.map((s) => <option key={s.repo} value={s.repo}>{s.name}</option>)}
              </select>
              <select aria-label="State" value={stateFilter} data-testid="toggles-filter-state" onChange={(e) => setStateFilter(e.target.value as ToggleState | '')} className={SELECT_CLS}>
                <option value="">Any state</option>
                {STATES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
              </select>
              {filtered && (
                <Button type="button" variant="ghost" size="sm" className="max-md:h-11" onClick={() => { setRepoFilter(''); setStateFilter('') }}>Clear filters</Button>
              )}
              {orphanCount > 0 && (
                <button
                  type="button" data-testid="orphan-count"
                  className="inline-flex items-center rounded-full bg-amber-500/15 px-3 text-xs font-medium ring-1 ring-inset ring-amber-500/40 max-md:min-h-11 md:h-8"
                  onClick={() => document.getElementById('orphans')?.scrollIntoView({ behavior: window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' })}
                >
                  {orphanCount} orphan smoke {orphanCount === 1 ? 'test' : 'tests'}
                </button>
              )}
            </div>
            {unreachable.map((s) => <Unreachable key={s.repo} service={s} onRetry={() => void query.refetch()} retrying={query.isFetching} />)}
            {orphanCount > 0 && (
              <div id="orphans" data-testid="orphans" className="scroll-mt-24 space-y-3">
                {orphanServices.map((s) => <OrphanSpecs key={s.repo} service={s} a={actions} />)}
              </div>
            )}
            {rows.length > 0 ? (
              mobile ? <Cards rows={rows} a={actions} /> : <Table rows={rows} a={actions} />
            ) : (
              <div data-testid="toggles-none" className="rounded-xl border border-dashed bg-card/50 px-6 py-10 text-center">
                <h3 className="text-sm font-semibold">{total === 0 ? 'No toggles yet' : 'No toggles match'}</h3>
                <p className="mt-1 text-sm text-muted-foreground">
                  {total === 0 ? 'Create one with PUT /__mifal/toggles/<name> on the service, or from the service’s code.' : 'Try another service or state.'}
                </p>
              </div>
            )}
            <TestersPanel services={services} />
          </div>
        )}
      </main>
      <AlertDialog open={pending !== null} onOpenChange={(o) => !o && setPending(null)}>
        <AlertDialogContent data-testid="toggle-confirm">
          <AlertDialogHeader>
            <AlertDialogTitle>{pending?.to === 'on' ? 'Turn on for everyone?' : 'Turn off for everyone?'}</AlertDialogTitle>
            <AlertDialogDescription>
              {pending && (
                <>
                  <span className="font-mono">{pending.row.toggle.name}</span> in {pending.row.service.name} will be{' '}
                  {pending.to === 'on' ? 'on for every user' : 'off for every user, testers included'} right away.
                </>
              )}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="toggle-confirm-cancel">Cancel</AlertDialogCancel>
            <AlertDialogAction
              data-testid="toggle-confirm-ok"
              variant={pending?.to === 'off' ? 'destructive' : 'default'}
              onClick={() => { if (pending) apply(pending.row, pending.to); setPending(null) }}
            >
              {pending?.to === 'on' ? 'Turn on' : 'Turn off'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <AlertDialog open={confirmingDelete !== null} onOpenChange={(o) => !o && setConfirmingDelete(null)}>
        <AlertDialogContent data-testid="toggle-delete-confirm">
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {confirmingDelete?.toggle.name}?</AlertDialogTitle>
            <AlertDialogDescription>Its history is removed too.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="toggle-delete-cancel">Cancel</AlertDialogCancel>
            <AlertDialogAction
              data-testid="toggle-delete-ok" variant="destructive"
              onClick={() => { if (confirmingDelete) confirmDelete(confirmingDelete); setConfirmingDelete(null) }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <HistoryDrawer target={history} onClose={() => setHistory(null)} />
    </div>
  )
}
