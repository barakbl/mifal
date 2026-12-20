import { useMemo, useState } from 'react'
import { ArrowDownIcon, ArrowUpIcon, LoaderCircleIcon } from 'lucide-react'
import { Hint } from '@/components/hint'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { formatRelative } from '@/lib/format-run'
import type { BrainImpactNote } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useBrainImpact, useFillerOn } from './hooks'
import { FLAG_HINT, FLAG_LABEL, IMPACT_SORT_LABEL, formatBytes, percent, rateText, sortImpact, type ImpactSortDir, type ImpactSortKey } from './impact'

function Stat({ id, label, value, hint }: { id: string; label: string; value: string | number; hint: string }) {
  return (
    <div data-testid={`impact-stat-${id}`} className="flex items-baseline gap-1.5">
      <dd className="text-base font-semibold tabular-nums">{value}</dd>
      <dt className="text-xs text-muted-foreground"><Hint text={hint}>{label}</Hint></dt>
    </div>
  )
}

function Flags({ note }: { note: BrainImpactNote }) {
  if (!note.flags.length) return null
  return (
    <ul data-testid="impact-flags" aria-label="Flags" className="mt-1 flex flex-wrap gap-1">
      {note.flags.map((f) => (
        <li key={f} data-testid={`flag-${f}`}>
          <Hint text={FLAG_HINT[f]}>
            <span className={cn('inline-flex h-5 items-center rounded-full px-2 text-[11px] font-medium',
              f === 'only_filler' ? 'bg-muted text-muted-foreground' : 'bg-amber-500/15 text-amber-700 dark:text-amber-300')}>
              {FLAG_LABEL[f]}
            </span>
          </Hint>
        </li>
      ))}
    </ul>
  )
}

function ImpactRow({ note }: { note: BrainImpactNote }) {
  const fill = useFillerOn()
  const num = (id: string, label: string, value: string | number, phone: boolean) => (
    <div key={id} className={cn('flex gap-1 sm:block', !phone && 'max-sm:hidden')}>
      <dt className="sm:sr-only">{label}</dt>
      <dd data-testid={`impact-${id}`} className="font-medium text-foreground">{value}</dd>
    </div>
  )
  return (
    <li data-testid={`impact-${note.id}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
      <div className="min-w-0 flex-1 basis-56">
        <p className="break-words text-sm font-medium">{note.title}</p>
        <Flags note={note} />
        {note.filler_off_since && (
          <p data-testid="filler-off" className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
            <span>Not used as filler since {note.filler_off_since}</span>
            <Button
              type="button" size="sm" variant="outline" className="max-md:h-11" data-testid="filler-on" disabled={fill.isPending}
              onClick={() => fill.mutate(note.id)}
            >
              {fill.isPending && <LoaderCircleIcon className="animate-spin" />} Turn filler back on
            </Button>
          </p>
        )}
      </div>
      <dl
        data-testid="impact-numbers" aria-label="Impact"
        className="order-last flex basis-full gap-x-4 text-xs tabular-nums text-muted-foreground sm:order-none sm:basis-auto sm:grid sm:grid-cols-[4rem_4rem_4rem_4rem_5rem_5rem] sm:gap-x-2 sm:text-right"
      >
        {num('delivered', 'Delivered', note.delivered, true)}
        {num('relevant', 'Relevant', note.relevant, false)}
        {num('with', 'With it', note.with_note, true)}
        {num('missed', 'Missed', note.missed, true)}
        {num('fixed', 'Fixed after', note.fixed_after.m ? `${note.fixed_after.n} of ${note.fixed_after.m}` : '–', false)}
        {num('last', 'Last delivered', note.last_delivered ? formatRelative(note.last_delivered) : 'never', false)}
      </dl>
    </li>
  )
}

/** The Impact view of the Knowledge page: per note, the failure it warns about with and without it (docs/brain.md §12). */
export function ImpactView() {
  const q = useBrainImpact()
  const [sortKey, setSortKey] = useState<ImpactSortKey>('delivered')
  const [sortDir, setSortDir] = useState<ImpactSortDir>('desc')
  const rows = useMemo(() => sortImpact(q.data?.notes ?? [], sortKey, sortDir), [q.data, sortKey, sortDir])
  if (q.isPending) return <Skeleton data-testid="impact-loading" className="h-48 w-full rounded-xl" />
  if (q.isError) {
    return (
      <div role="alert" data-testid="impact-error" className="rounded-xl border px-4 py-6 text-center text-sm">
        <p>Couldn’t load the impact of the notes.</p>
        <Button className="mt-3 max-md:h-11" variant="outline" onClick={() => void q.refetch()} disabled={q.isFetching}>Retry</Button>
      </div>
    )
  }
  const { summary: s, baseline: b } = q.data
  return (
    <section data-testid="impact-view" aria-label="Impact of the notes" className="min-w-0">
      <div data-testid="impact-summary" role="group" aria-label="The last 7 days" className="rounded-xl border bg-card px-4 py-3">
        <p className="text-xs font-medium text-muted-foreground">Last 7 days</p>
        <dl className="mt-1.5 flex flex-wrap gap-x-5 gap-y-1.5">
          <Stat id="steps" label="steps" value={s.steps} hint="Agent steps whose prompt had notes from the brain." />
          <Stat id="bytes" label="of brain per prompt" value={formatBytes(s.avg_brain_bytes)} hint="Average size of the brain section of a prompt." />
          <Stat id="filler" label="of notes were filler" value={percent(s.filler_share)} hint="Notes put in only to fill up to the minimum, with no match." />
          <Stat id="with" label="failures with the note" value={s.with_note} hint="A failed check a note warns about, and the note was in the Coder’s prompt." />
          <Stat id="missed" label="with the note missing" value={s.missed} hint="A failed check a note warns about, and the note was not in the Coder’s prompt." />
        </dl>
        <p data-testid="impact-baseline" className="mt-2 text-xs text-muted-foreground">
          Failed checks no note warns about pass on the next try {rateText(b.fixed, b.total)}.
        </p>
      </div>
      {rows.length === 0 ? (
        <p data-testid="impact-empty" className="mt-4 rounded-xl border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
          No note has been delivered yet.
        </p>
      ) : (
        <>
          <div className="mt-4 flex flex-wrap items-center gap-2" data-testid="impact-controls">
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
              Sort by
              <select
                value={sortKey} aria-label="Sort impact by" data-testid="impact-sort"
                onChange={(e) => { const k = e.target.value as ImpactSortKey; setSortKey(k); setSortDir(k === 'title' ? 'asc' : 'desc') }}
                className="h-9 rounded-lg border bg-background px-2 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11"
              >
                {(Object.keys(IMPACT_SORT_LABEL) as ImpactSortKey[]).map((k) => <option key={k} value={k}>{IMPACT_SORT_LABEL[k]}</option>)}
              </select>
            </label>
            <Button
              type="button" size="sm" variant="outline" className="max-md:h-11 max-md:min-w-11" data-testid="impact-sort-dir"
              aria-label={sortDir === 'asc' ? 'Ascending, switch to descending' : 'Descending, switch to ascending'}
              onClick={() => setSortDir(sortDir === 'asc' ? 'desc' : 'asc')}
            >
              {sortDir === 'asc' ? <ArrowUpIcon /> : <ArrowDownIcon />}
            </Button>
          </div>
          <div aria-hidden data-testid="impact-header" className="mt-3 hidden gap-x-3 px-4 pb-1 text-xs text-muted-foreground sm:flex">
            <span className="min-w-0 flex-1" />
            <span className="grid grid-cols-[4rem_4rem_4rem_4rem_5rem_5rem] gap-x-2 text-right">
              <span>Delivered</span><span>Relevant</span><span>With it</span><span>Missed</span><span>Fixed after</span><span>Last</span>
            </span>
          </div>
          <ul className="divide-y rounded-xl border bg-card shadow-[var(--shadow-card)] max-sm:mt-3" aria-label="Impact by note">
            {rows.map((n) => <ImpactRow key={n.id} note={n} />)}
          </ul>
        </>
      )}
    </section>
  )
}
