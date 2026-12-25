import { useMemo, useState } from 'react'
import { CheckIcon, FilterXIcon, ListChecksIcon, PlusIcon, RotateCwIcon, SearchXIcon, TriangleAlertIcon } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { ABOVE_TAB_BAR } from '@/components/mobile-tab-bar'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { usePageTitle } from '@/hooks/use-page-title'
import type { Autonomy, CloseRequest, TriageTicket } from '@/lib/api/types'
import { useNow } from '@/lib/format-run'
import { NewTicketDialog } from '@/features/board/NewTicketDialog'
import { RepoScope, triageTicketPath, useRepos } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { CloseDialog } from './CloseDialog'
import { AUTONOMY_LEVELS, autonomyLabel } from '@/features/autonomy/lib'
import { useApplyTriage, useCloseTickets, useRepoName, useTriage, useUndoBatches, type AppliedBatch, type ApplyOutcome } from './hooks'
import { BugsAfterMerge } from './BugsAfterMerge'
import { TriageRow } from './TriageRow'
import { TriageShell } from './TriageShell'
import { TriageSkeleton } from './TriageSkeleton'
import { UndoBatchBar } from './UndoBatchBar'
import { AGE_OPTIONS, canApply, groupByRepo, isFiltered, numberList, parseFilters, plural, serializeFilters, ticketKey, toApiFilters, UNDO_MINUTES, undoErrorCopy, type AgeId, type TriageUiFilters } from './lib'

const SELECT = 'h-9 min-w-0 rounded-lg border border-input bg-background px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11 [@media(pointer:coarse)]:h-11'

function Filters({ filters, onChange, disabled, hideClear }: { filters: TriageUiFilters; onChange: (f: TriageUiFilters) => void; disabled?: boolean; hideClear?: boolean }) {
  const repos = useRepos().data?.repos ?? []
  return (
    <div data-testid="triage-filters" role="search" className="mb-4 grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-end">
      <label className="flex min-w-0 flex-col gap-1 text-xs font-medium text-muted-foreground">
        Repo
        <select data-testid="filter-repo" className={SELECT} disabled={disabled} value={filters.repo ?? ''} onChange={(e) => onChange({ ...filters, repo: e.target.value || null })}>
          <option value="">All repos</option>
          {repos.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
          {filters.repo && !repos.some((r) => r.id === filters.repo) && <option value={filters.repo}>{filters.repo}</option>}
        </select>
      </label>
      <label className="flex min-w-0 flex-col gap-1 text-xs font-medium text-muted-foreground">
        Age
        <select data-testid="filter-age" className={SELECT} disabled={disabled} value={filters.age} onChange={(e) => onChange({ ...filters, age: e.target.value as AgeId })}>
          {AGE_OPTIONS.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
        </select>
      </label>
      {isFiltered(filters) && !hideClear && (
        <Button variant="ghost" size="sm" data-testid="filters-clear" disabled={disabled} className="col-span-2 justify-self-start max-md:h-11 sm:col-span-1" onClick={() => onChange({ repo: null, age: 'any' })}>
          <FilterXIcon aria-hidden />Clear filters
        </Button>
      )}
    </div>
  )
}

function ListError({ message, fetching, onRetry, stale }: { message: string; fetching: boolean; onRetry: () => void; stale: boolean }) {
  return (
    <div role="alert" data-testid="triage-error" className="mb-4 flex flex-col gap-3 rounded-xl border border-destructive/40 bg-destructive/5 p-4 sm:flex-row sm:items-center">
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <TriangleAlertIcon className="mt-0.5 size-5 shrink-0 text-destructive" aria-hidden />
        <div className="min-w-0 text-sm">
          <p className="font-semibold">Couldn’t load untriaged issues</p>
          <p className="mt-0.5 break-words text-muted-foreground">{message || 'The server did not respond.'}</p>
          {stale && <p className="mt-0.5 text-xs text-muted-foreground">Showing the last loaded list below. Nothing in it can be changed until it loads again.</p>}
        </div>
      </div>
      <Button data-testid="triage-retry" variant="outline" className="max-md:h-11 max-md:w-full" onClick={onRetry} disabled={fetching}>
        <RotateCwIcon className={fetching ? 'animate-spin' : ''} aria-hidden />Retry
      </Button>
    </div>
  )
}

/** "New ticket": the form of a new ticket, which ends with the board step. Every ticket a person creates starts here. */
function NewTicketButton({ filterRepo }: { filterRepo: string | null }) {
  const repos = useRepos().data?.repos ?? []
  const [open, setOpen] = useState(false)
  const [picked, setPicked] = useState<string | null>(null)
  const lastRepo = useRepos().data?.last_repo ?? null
  const repo = [picked, filterRepo, lastRepo].find((id) => id && repos.some((r) => r.id === id)) ?? repos[0]?.id ?? null
  if (!repo) return null
  return (
    <>
      <Button data-testid="triage-new-ticket" onClick={() => setOpen(true)} className="max-md:h-11">
        <PlusIcon aria-hidden />New ticket
      </Button>
      <RepoScope repo={repo}>
        <NewTicketDialog
          open={open}
          onOpenChange={setOpen}
          repoControl={repos.length > 1 && (
            <div className="mt-1 flex items-center gap-2 text-sm text-muted-foreground">
              <span id="new-ticket-repo-label">Repo</span>
              <Select value={repo} items={repos.map((r) => ({ value: r.id, label: r.name }))} onValueChange={(v) => setPicked(v as string)}>
                <SelectTrigger aria-labelledby="new-ticket-repo-label" data-testid="new-ticket-repo" className="h-11 min-w-0 md:h-9">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent alignItemWithTrigger={false}>
                  {repos.map((r) => <SelectItem key={r.id} value={r.id} className="min-h-11 md:min-h-0">{r.name}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
          )}
        />
      </RepoScope>
    </>
  )
}

/** Untriaged tickets of every repo: filters, select and apply the stored suggestions in bulk, undo the batch in one click. */
export default function TriagePage() {
  usePageTitle(['Triage'])
  const [params, setParams] = useSearchParams()
  const filters = useMemo(() => parseFilters(params), [params])
  const q = useTriage(useMemo(() => toApiFilters(filters), [filters]))
  const repoName = useRepoName()
  const now = useNow(true, 30_000)
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  const navigate = useNavigate()
  const apply = useApplyTriage()
  const [bulkLevel, setBulkLevel] = useState<Autonomy | null>(null) // #623: null = each ticket's own suggestion
  const undoBatches = useUndoBatches()
  const [applied, setApplied] = useState<{ outcome: ApplyOutcome; batches: AppliedBatch[] } | null>(null)
  const [undoError, setUndoError] = useState<string | null>(null)
  const closer = useCloseTickets()
  const [closing, setClosing] = useState<TriageTicket[] | null>(null)
  /** why a ticket could not be closed, by ticket: it keeps its row and shows this */
  const [closeErrors, setCloseErrors] = useState<ReadonlyMap<string, string>>(new Map())
  const [closedCount, setClosedCount] = useState<number | null>(null)
  /** how many of the last close attempt failed */
  const [failedCount, setFailedCount] = useState(0)

  const items: TriageTicket[] = useMemo(() => q.data?.items ?? [], [q.data])
  // a ticket that left the list (triaged elsewhere, closed) leaves the selection
  const selected = useMemo(() => new Set(items.filter((t) => picked.has(ticketKey(t))).map(ticketKey)), [items, picked])
  const applicableSelected = useMemo(() => items.filter((t) => selected.has(ticketKey(t)) && canApply(t)), [items, selected])
  const withSuggestion = useMemo(() => items.filter(canApply).length, [items])
  const stale = q.isError && q.data !== undefined
  const live = batchesLive(applied?.batches ?? [], now)

  const setFilters = (f: TriageUiFilters) => setParams(serializeFilters(f), { replace: true })
  const toggle = (t: TriageTicket) => setPicked((s) => {
    const next = new Set(s)
    if (!next.delete(ticketKey(t))) next.add(ticketKey(t))
    return next
  })
  const allSelected = items.length > 0 && items.every((t) => selected.has(ticketKey(t)))
  const toggleAll = () => setPicked(allSelected ? new Set() : new Set(items.map(ticketKey)))
  /** The wizard is per repo: the queue is the tickets of the first one's repo, in list order. */
  const open = (tickets: TriageTicket[]) => {
    const first = tickets[0]
    if (!first) return
    const queue = tickets.filter((t) => t.repo === first.repo).map((t) => t.number)
    navigate(triageTicketPath(first.repo, first.number), { state: { queue, age: filters.age, ...(bulkLevel ? { level: bulkLevel } : {}) } })
  }
  /** When the tickets span repos the queue stops at the first repo's: say how many of them it holds. */
  const partial = (tickets: TriageTicket[]) => {
    const first = tickets[0]
    if (!first) return null
    const n = tickets.filter((t) => t.repo === first.repo).length
    return n < tickets.length ? `${n} of ${tickets.length} in ${repoName(first.repo)}` : null
  }
  const rowQueue = (t: TriageTicket) => items.filter((x) => x.repo === t.repo).map((x) => x.number)

  const onApply = (ready = false) => {
    const groups = groupByRepo(items, new Set(applicableSelected.map(ticketKey)))
    setUndoError(null)
    apply.mutate({ groups, autonomy: bulkLevel ?? undefined, ready }, {
      onSuccess: (outcome) => {
        setPicked(new Set())
        if (ready) { // in Ready a run has started: nothing to undo, so no undo bar
          const moved = outcome.batches.reduce((n, b) => n + b.numbers.length, 0)
          if (moved) toast.success(`Moved ${moved} ${moved === 1 ? 'ticket' : 'tickets'} to Ready`, { description: "It can't be undone: runs have started." })
          setApplied(outcome.skipped.length + outcome.failed.length > 0 ? { outcome, batches: [] } : null)
          return
        }
        setApplied({ outcome, batches: outcome.batches })
      },
    })
  }
  const onClose = (body: CloseRequest) => {
    if (!closing) return
    const tickets = closing
    closer.mutate({ tickets: tickets.map((t) => ({ repo: t.repo, number: t.number })), body }, {
      onSuccess: (out) => {
        const errors = new Map(closeErrors)
        for (const t of tickets) errors.delete(ticketKey(t))
        for (const f of out.failed) errors.set(ticketKey(f), f.message)
        setCloseErrors(errors)
        setClosedCount(out.closed.length)
        setFailedCount(out.failed.length)
        setPicked((s) => new Set([...s].filter((k) => !out.closed.some((c) => ticketKey(c) === k))))
        setClosing(null)
      },
    })
  }
  const onUndoAll = () => {
    if (!applied) return
    setUndoError(null)
    undoBatches.mutate(applied.batches, {
      onSuccess: (r) => {
        if (r.skipped > 0) {
          setUndoError(`${plural(r.undone, 'ticket')} back in the list; ${r.skipped} could not be undone (the window passed or the ticket moved on).`)
          // a second "Undo all" targets only what is left
          setApplied((a) => a && { ...a, batches: r.remaining })
        } else setApplied(null)
      },
      onError: (e) => setUndoError(undoErrorCopy(e)),
    })
  }

  const subtitle = q.isSuccess
    ? `${q.data.untriaged_count === 0 ? 'No new issues to triage.' : `${plural(q.data.untriaged_count, 'new issue')} to triage.`} Each one has a board suggestion from Haiku; nothing is assigned until you confirm.`
    : 'New GitHub issues from your connected repos. Nothing is assigned until you confirm.'

  let body: React.ReactNode
  if (q.isPending) {
    body = (
      <>
        <div aria-hidden className="mb-4 grid grid-cols-2 gap-2 sm:flex"><Skeleton className="h-[3.25rem] sm:w-40" /><Skeleton className="h-[3.25rem] sm:w-40" /></div>
        <TriageSkeleton />
      </>
    )
  } else if (q.isError && !q.data) {
    body = <ListError message={(q.error as Error).message} fetching={q.isFetching} onRetry={() => void q.refetch()} stale={false} />
  } else if (items.length === 0 && (!isFiltered(filters) || q.data?.untriaged_count === 0)) {
    body = (
      <section data-testid="triage-empty" className="mb-8 flex flex-col items-center rounded-2xl border border-dashed px-6 py-12 text-center">
        <div className="mb-4 grid size-11 place-items-center rounded-full bg-status-ok/15 text-status-ok"><CheckIcon className="size-5" aria-hidden /></div>
        <h2 className="text-base font-semibold">All triaged</h2>
        <p className="mt-1 max-w-sm text-sm text-muted-foreground">No untriaged issues in your connected repos. New issues show up here, and you get a notification when they arrive.</p>
      </section>
    )
  } else if (items.length === 0) {
    body = (
      <>
        <Filters filters={filters} onChange={setFilters} hideClear />
        <div data-testid="triage-no-match" className="flex flex-col items-center rounded-2xl border border-dashed px-6 py-12 text-center">
          <div className="mb-4 grid size-11 place-items-center rounded-full bg-muted text-muted-foreground"><SearchXIcon className="size-5" aria-hidden /></div>
          <h2 className="text-base font-semibold">No issues match these filters</h2>
          <Button variant="outline" className="mt-4 max-md:h-11" onClick={() => setFilters({ repo: null, age: 'any' })}>Clear filters</Button>
        </div>
      </>
    )
  } else {
    body = (
      <>
        {stale && <ListError message={(q.error as Error).message} fetching={q.isFetching} onRetry={() => void q.refetch()} stale />}
        <Filters filters={filters} onChange={setFilters} disabled={stale} />
        <BugsAfterMerge items={items} now={now} repoName={repoName} />
        <Button data-testid="start-triage" className="mb-4 h-11 w-full sm:h-9 sm:w-auto" disabled={stale || items.length === 0} onClick={() => open(items)}>
          <ListChecksIcon aria-hidden />{partial(items) ? `Triage ${partial(items)} one by one` : isFiltered(filters) ? `Triage ${items.length} filtered one by one` : `Triage all ${items.length} one by one`}
        </Button>
        {/* stale: still readable (checkboxes and chips shown), deliberately dimmed and inert */}
        <div
          data-testid="triage-list"
          data-stale={stale}
          aria-disabled={stale || undefined}
          inert={stale}
          className={cn('overflow-hidden rounded-xl border bg-card transition-opacity', stale && 'opacity-60')}
        >
          <div className="flex items-center gap-3 border-b px-3 py-2 text-xs text-muted-foreground sm:px-4">
            <label className="-m-2.5 grid size-11 place-items-center md:-m-2 md:size-9">
              <input
                type="checkbox"
                data-testid="triage-select-all"
                aria-label="Select all"
                checked={allSelected}
                disabled={items.length === 0}
                onChange={toggleAll}
                className="size-4 accent-[var(--brand)] disabled:opacity-40"
              />
            </label>
            <span className="flex-1">{plural(items.length, 'issue')}{withSuggestion < items.length && ` · ${withSuggestion} with a suggestion`}</span>
            <span className="hidden md:inline">Suggestion</span>
          </div>
          <ul className="divide-y">
            {items.map((t) => (
              <TriageRow key={ticketKey(t)} ticket={t} repoName={repoName(t.repo)} selected={selected.has(ticketKey(t))} onToggle={() => toggle(t)} onClose={() => { setClosedCount(null); setClosing([t]) }} error={closeErrors.get(ticketKey(t))} now={now} queue={rowQueue(t)} age={filters.age} />
            ))}
          </ul>
        </div>
      </>
    )
  }

  return (
    <TriageShell title="Triage" subtitle={subtitle} action={<NewTicketButton filterRepo={filters.repo} />}>
      {body}
      {closedCount !== null && (
        <p role="status" data-testid="close-summary" className="mt-3 text-sm text-muted-foreground">
          {closedCount > 0 ? `${plural(closedCount, 'ticket')} closed${failedCount > 0 ? `, ${failedCount} failed (see the rows)` : ''}. You can undo it from Recently triaged.` : `${plural(failedCount, 'ticket')} could not be closed (see the rows).`}
          <button type="button" data-testid="close-summary-dismiss" className="ml-2 underline underline-offset-2 hover:text-foreground max-md:py-2" onClick={() => setClosedCount(null)}>Dismiss</button>
        </p>
      )}
      <CloseDialog
        open={closing !== null} count={closing?.length ?? 0}
        title={closing && closing.length === 1 ? String(closing[0].number) : numberList((closing ?? []).map((t) => t.number))}
        pending={closer.isPending} error={closer.isError ? 'The server could not be reached.' : null}
        onConfirm={onClose} onCancel={() => setClosing(null)}
      />
      {((applied && (live.length > 0 || applied.outcome.skipped.length + applied.outcome.failed.length > 0)) || (selected.size > 0 && !stale)) && (
        <div data-testid="bottom-bars" className={cn('sticky bottom-3 z-30 mt-3 flex flex-col gap-2 md:bottom-[calc(0.75rem+var(--safe-bottom))]', ABOVE_TAB_BAR)}>
      {applied && live.length > 0 && (
        <UndoBatchBar
          outcome={applied.outcome}
          batches={live}
          undoing={undoBatches.isPending}
          undoError={undoError}
          onUndo={onUndoAll}
          onDismiss={() => setApplied(null)}
        />
      )}
      {applied && live.length === 0 && applied.outcome.skipped.length + applied.outcome.failed.length > 0 && (
        <UndoBatchBar outcome={applied.outcome} batches={[]} undoing={false} undoError={null} onUndo={onUndoAll} onDismiss={() => setApplied(null)} />
      )}
      {selected.size > 0 && !stale && (
        <div
          role="region"
          aria-label="Bulk actions"
          data-testid="bulk-bar"
          className="flex flex-wrap items-center gap-2 rounded-xl border bg-popover p-2.5 pl-4 shadow-lg ring-1 ring-foreground/5"
        >
          <strong data-testid="bulk-count" className="min-w-0 flex-1 truncate text-sm max-md:basis-full">{selected.size} selected</strong>
          <BulkLevel value={bulkLevel} onChange={setBulkLevel} />
          <Button variant="ghost" size="sm" data-testid="bulk-clear" className="max-md:h-11" onClick={() => setPicked(new Set())}>Clear</Button>
          <Button variant="outline" size="sm" data-testid="bulk-triage" className="max-md:h-11" onClick={() => open(items.filter((t) => selected.has(ticketKey(t))))}>{(() => { const p = partial(items.filter((t) => selected.has(ticketKey(t)))); return p ? `Triage ${p}` : 'Triage selected' })()}</Button>
          <Button variant="outline" size="sm" data-testid="bulk-close" className="max-md:h-11" onClick={() => { setClosedCount(null); setClosing(items.filter((t) => selected.has(ticketKey(t)))) }}>Close selected</Button>
          <Button size="sm" data-testid="bulk-apply" className="max-md:h-11" disabled={apply.isPending || applicableSelected.length === 0} onClick={() => onApply()}>
            {apply.isPending ? 'Applying…' : `Apply suggestions (${applicableSelected.length})`}
          </Button>
          <Button variant="outline" size="sm" data-testid="bulk-apply-ready" className="max-md:h-11" disabled={apply.isPending || applicableSelected.length === 0} onClick={() => onApply(true)}>
            Apply &amp; Ready ({applicableSelected.length})
          </Button>
        </div>
      )}
        </div>
      )}
    </TriageShell>
  )
}

/** "Level for all": Suggested (each ticket's own) or one autonomy level for every selected ticket. */
function BulkLevel({ value, onChange }: { value: Autonomy | null; onChange: (v: Autonomy | null) => void }) {
  const options: { v: Autonomy | null; label: string }[] = [{ v: null, label: 'Suggested' }, ...AUTONOMY_LEVELS.map((l) => ({ v: l.level as Autonomy | null, label: String(l.level) }))]
  return (
    <div className="flex basis-full flex-wrap items-center gap-2" data-testid="bulk-level">
      <span id="bulk-level-label" className="text-xs text-muted-foreground">Autonomy for all</span>
      <div role="radiogroup" aria-labelledby="bulk-level-label" className="flex gap-1">
        {options.map((o) => (
          <button
            key={String(o.v)} type="button" role="radio" aria-checked={value === o.v} data-testid={`bulk-level-${o.v ?? 'suggested'}`}
            onClick={() => onChange(o.v)}
            className={cn('min-h-11 rounded-lg px-3 text-sm ring-1 ring-inset outline-none focus-visible:ring-2 focus-visible:ring-ring md:min-h-8', value === o.v ? 'bg-accent font-medium ring-2 ring-foreground' : 'bg-card ring-border hover:bg-muted')}
          >
            {o.label}
          </button>
        ))}
      </div>
      <span data-testid="bulk-level-note" className="basis-full text-xs text-muted-foreground">{value ? autonomyLabel(value) : 'Each ticket keeps the level Haiku suggested'}</span>
    </div>
  )
}

/** The batches whose undo window is still open. */
function batchesLive(batches: AppliedBatch[], now: number): AppliedBatch[] {
  return batches.filter((b) => now - b.at < UNDO_MINUTES * 60_000)
}
