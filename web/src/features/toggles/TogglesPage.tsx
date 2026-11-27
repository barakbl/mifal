import { useMemo, useState } from 'react'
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
import type { ServiceToggles, ToggleState, ToggleView } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { HistoryDrawer } from './HistoryDrawer'
import { useCleanupTicket, useSetToggle, useToggles } from './hooks'
import { age, cleanupDue, STATES } from './lib'
import { StateSwitch } from './StateSwitch'
import { TestersPanel } from './TestersPanel'

interface Row { service: ServiceToggles; toggle: ToggleView }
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
      </div>
      <Button type="button" variant="outline" size="sm" className="max-md:h-11" onClick={onRetry} disabled={retrying}>
        <RotateCwIcon className={retrying ? 'animate-spin' : ''} /> Retry
      </Button>
    </div>
  )
}

function Refs({ t }: { t: ToggleView }) {
  if (t.ticket === null && t.pr === null) return <span className="text-muted-foreground">–</span>
  return (
    <span className="inline-flex flex-wrap gap-1.5 font-mono text-xs">
      {t.ticket !== null && <span data-testid="toggle-ticket" title="Ticket">#{t.ticket}</span>}
      {t.pr !== null && <span data-testid="toggle-pr" title="Pull request" className="text-muted-foreground">PR #{t.pr}</span>}
    </span>
  )
}

function Meta({ t }: { t: ToggleView }) {
  return (
    <span className="text-xs text-muted-foreground">
      {t.changed_by || 'unknown'} · <time dateTime={t.changed_at} title={t.changed_at}>{relativeTime(t.changed_at) || '–'}</time>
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
}

function RowActions({ row, a }: { row: Row; a: Actions }) {
  const id = `${row.service.repo}-${row.toggle.name}`
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <Button type="button" variant="ghost" size="sm" data-testid={`toggle-history-${id}`} className="max-md:h-11" onClick={() => a.onHistory(row)}>
        <HistoryIcon /> History
      </Button>
      {a.tickets[id] ? (
        <a
          href={a.tickets[id].url} target="_blank" rel="noreferrer" data-testid={`toggle-cleanup-ticket-${id}`}
          className="inline-flex items-center gap-1 rounded-lg px-2.5 text-sm font-medium underline underline-offset-4 hover:text-brand max-md:min-h-11"
        >
          Cleanup ticket #{a.tickets[id].number}
        </a>
      ) : cleanupDue(row.toggle) && (
        <Button
          type="button" variant="outline" size="sm" data-testid={`toggle-cleanup-${id}`} className="max-md:h-11"
          disabled={a.cleaning === id} onClick={() => a.onCleanup(row)}
          title="On for 14 days or more: open a ticket that removes the toggle and the old code path"
        >
          <TrashIcon /> {a.cleaning === id ? 'Creating…' : 'Create cleanup ticket'}
        </Button>
      )}
    </span>
  )
}

function Table({ rows, a }: { rows: Row[]; a: Actions }) {
  return (
    <div data-testid="toggles-list" className="overflow-x-auto rounded-xl border bg-card">
      <table className="w-full text-left text-sm">
        <thead className="border-b bg-muted/40 text-xs text-muted-foreground">
          <tr>
            {['Service', 'Toggle', 'State', 'Ticket / PR', 'Age', 'Last change', ''].map((h, i) => <th key={i} scope="col" className={cn('px-3 py-2 font-medium', (i === 3 || i === 4) && 'max-lg:hidden')}>{h}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y">
          {rows.map((row) => {
            const id = `${row.service.repo}-${row.toggle.name}`
            return (
              <tr key={id} data-testid="toggle-row" className="align-middle">
                <td className="px-3 py-2.5 text-muted-foreground">{row.service.name}</td>
                <td className="max-w-72 px-3 py-2.5">
                  <p className="font-mono text-[13px] font-medium">{row.toggle.name}</p>
                  {row.toggle.description && <p className="truncate text-xs text-muted-foreground" title={row.toggle.description}>{row.toggle.description}</p>}
                </td>
                <td className="px-3 py-2.5">
                  <StateSwitch id={id} label={row.toggle.name} value={row.toggle.state} disabled={a.busy === id} onChange={(s) => a.onChange(row, s)} />
                </td>
                <td className="px-3 py-2.5 max-lg:hidden"><Refs t={row.toggle} /></td>
                <td className="px-3 py-2.5 tabular-nums text-muted-foreground max-lg:hidden" title={row.toggle.created_at}>{age(row.toggle.created_at)}</td>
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

function Cards({ rows, a }: { rows: Row[]; a: Actions }) {
  return (
    <ul data-testid="toggles-list" className="space-y-3">
      {rows.map((row) => {
        const id = `${row.service.repo}-${row.toggle.name}`
        return (
          <li key={id} data-testid="toggle-row" className="rounded-xl border bg-card p-3.5">
            <p className="text-xs text-muted-foreground">{row.service.name}</p>
            <p className="font-mono text-sm font-medium break-all">{row.toggle.name}</p>
            {row.toggle.description && <p className="mt-0.5 text-xs text-muted-foreground">{row.toggle.description}</p>}
            <StateSwitch id={id} label={row.toggle.name} value={row.toggle.state} disabled={a.busy === id} className="mt-3 max-md:flex max-md:w-full" onChange={(s) => a.onChange(row, s)} />
            <div className="mt-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <Refs t={row.toggle} />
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

export default function TogglesPage() {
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
  const [history, setHistory] = useState<{ repo: string; service: string; name: string } | null>(null)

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
  const onChange = (row: Row, to: ToggleState) => (to === 'testers' ? apply(row, to) : setPending({ row, to }))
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
    busy, cleaning, tickets, onChange, onCleanup,
    onHistory: (row) => setHistory({ repo: row.service.repo, service: row.service.name, name: row.toggle.name }),
  }
  const filtered = repoFilter !== '' || stateFilter !== ''

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className={cn('mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10', TAB_BAR_PAD)}>
        <PageHeader title="Toggles" description="Feature toggles of every service with a prod. Changes apply to the live service right away.">
          <Button type="button" variant="outline" className="max-md:h-11" data-testid="toggles-refresh" onClick={() => void query.refetch()} disabled={query.isFetching}>
            <RotateCwIcon className={query.isFetching ? 'animate-spin' : ''} /> Refresh
          </Button>
        </PageHeader>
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
            </div>
            {unreachable.map((s) => <Unreachable key={s.repo} service={s} onRetry={() => void query.refetch()} retrying={query.isFetching} />)}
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
      <HistoryDrawer target={history} onClose={() => setHistory(null)} />
    </div>
  )
}
