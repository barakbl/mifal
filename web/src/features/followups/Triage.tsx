import { Hint } from '@/components/hint'
import { ArchiveIcon, ExternalLinkIcon, RotateCcwIcon, TriangleAlertIcon } from 'lucide-react'
import { Link, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { FilterChip } from './FilterChip'
import { when } from './FollowUpCard'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { api, qk } from '@/lib/api/client'
import type { FollowUp, TriageSummary } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useTriagedFollowUps, useTriageSummary } from './hooks'

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** "12 duplicates merged · 31 closed: code changed · 1 cleanup ticket"; null when triage did nothing this week. */
export function triageText(s: TriageSummary): string | null {
  const parts: string[] = []
  if (s.duplicates_merged > 0) parts.push(plural(s.duplicates_merged, 'duplicate') + ' merged')
  if (s.closed_removed > 0) parts.push(`${s.closed_removed} closed: file removed`)
  if (s.closed_changed > 0) parts.push(`${s.closed_changed} closed: code changed`)
  if (s.cleanup_tickets > 0) parts.push(plural(s.cleanup_tickets, 'cleanup ticket'))
  return parts.length ? parts.join(' · ') : null
}

/** `?triaged=1`: the "Closed by triage" list instead of the pending one. */
export function useTriagedView(): [boolean, (on: boolean) => void] {
  const [params, setParams] = useSearchParams()
  const on = params.get('triaged') === '1'
  const set = (v: boolean) => setParams((p) => {
    const next = new URLSearchParams(p)
    if (v) next.set('triaged', '1')
    else next.delete('triaged')
    return next
  }, { replace: true })
  return [on, set]
}

/** What triage did in the last 7 days, the high-impact button and the "Closed by triage" filter. */
export function TriageStrip({ triaged, onTriaged, onHigh }: { triaged: boolean; onTriaged: (on: boolean) => void; onHigh?: () => void }) {
  const { data } = useTriageSummary()
  const closed = useTriagedFollowUps(true)
  const text = data ? triageText(data) : null
  const high = data?.high_pending ?? 0
  return (
    <div data-testid="triage-strip" className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2">
      {high > 0 && !triaged && !onHigh && (
        <span data-testid="high-pending" className="inline-flex h-7 items-center gap-1.5 rounded-full bg-destructive/10 px-2.5 text-xs font-medium text-destructive dark:bg-destructive/20">
          <TriangleAlertIcon className="size-3" /> {high} high-impact pending
        </span>
      )}
      {high > 0 && !triaged && onHigh && (
        <button
          type="button"
          data-testid="high-pending"
          onClick={onHigh}
          className="inline-flex h-7 items-center gap-1.5 rounded-full border border-transparent bg-destructive/10 px-2.5 text-xs font-medium text-destructive transition-colors hover:bg-destructive/20 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring max-md:h-11 max-md:px-3.5 max-md:text-sm dark:bg-destructive/20"
        >
          <TriangleAlertIcon className="size-3" /> {high} high-impact pending
        </button>
      )}
      {text && <p data-testid="triage-summary" className="min-w-0 text-sm break-words text-muted-foreground"><Hint text={"Triage in the last 7 days"}>{text}</Hint></p>}
      <FilterChip pressed={triaged} testId="filter-triaged" describedBy="triaged-hint" onClick={() => onTriaged(!triaged)}>
        <ArchiveIcon className="size-3.5" /> Closed by triage
        {closed.data && <span className={cn('tabular-nums', triaged ? 'opacity-80' : 'text-muted-foreground')} data-testid="triaged-count">{closed.data.length}</span>}
      </FilterChip>
      <span id="triaged-hint" className="sr-only">Shows what triage closed instead of the pending list.</span>
    </div>
  )
}

function TriagedItem({ item, repo, busy, onReopen }: { item: FollowUp; repo: string; busy: boolean; onReopen: () => void }) {
  return (
    <li data-testid="triaged-item" className="flex flex-col gap-3 rounded-xl border bg-card p-4 sm:flex-row sm:items-start sm:gap-4">
      <div className="min-w-0 flex-1">
        <p className="font-medium break-words">{item.summary}</p>
        {item.file && <p className="mt-1 font-mono text-xs break-all text-muted-foreground">{item.file}{item.line ? `:${item.line}` : ''}</p>}
        <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          <Badge variant="outline" data-testid="closed-reason">{item.closed_reason ?? 'closed by triage'}</Badge>
          {item.closed_at && <span data-testid="closed-at">Closed {when(item.closed_at)}</span>}
          {(item.seen ?? 1) > 1 && <span>seen ×{item.seen}</span>}
          {item.pr_url && (
            <a href={item.pr_url} target="_blank" rel="noopener noreferrer" data-testid="triaged-source" className="inline-flex items-center gap-1 underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-ring max-md:py-2">
              {item.pr_number ? `PR #${item.pr_number}` : 'PR'} <ExternalLinkIcon className="size-3" aria-hidden />
            </a>
          )}
          <Link to={repoPath(repo, `/runs/${encodeURIComponent(item.run_ticket)}/${item.run_seq}`)} data-testid="triaged-run" className="underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-ring max-md:py-2">
            #{item.run_ticket}{item.ticket_title ? ` ${item.ticket_title}` : ''}
          </Link>
        </p>
      </div>
      <Button type="button" size="sm" variant="outline" className="max-md:h-11 max-sm:w-full" disabled={busy} onClick={onReopen}>
        <RotateCcwIcon /> Reopen
      </Button>
    </li>
  )
}

/** The items triage closed, each with its reason and a Reopen button. */
export function TriagedList({ onLeave }: { onLeave?: () => void }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const query = useTriagedFollowUps(true)
  const reopen = useMutation({
    mutationFn: (id: number) => api.reopenFollowUp(repo, id),
    onSuccess: () => toast.success('Reopened. It is back in the pending list'),
    onError: (e: Error) => toast.error('Could not reopen it', { description: e.message }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: qk.followUps(repo) })
      void qc.invalidateQueries({ queryKey: qk.followUpTriage(repo) })
    },
  })
  if (query.isError) return <LoadError title="Could not load the triaged follow-ups" error={query.error} onRetry={() => void query.refetch()} retrying={query.isFetching} />
  if (query.isPending) return <div className="space-y-2" aria-busy="true" aria-label="Loading follow-ups">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-20 w-full rounded-xl" />)}</div>
  if (query.data.length === 0) {
    return (
      <div data-testid="triaged-empty" className="rounded-2xl border border-dashed px-6 py-10 text-center text-sm text-muted-foreground">
        <p>Triage has not closed anything. Turn off "Closed by triage" to see the pending list.</p>
        {onLeave && <Button type="button" variant="outline" className="mt-3 max-md:h-11" onClick={onLeave}>Show pending</Button>}
      </div>
    )
  }
  return (
    <ul className="space-y-3">
      {query.data.map((it) => (
        <TriagedItem key={it.id} item={it} repo={repo} busy={reopen.isPending && reopen.variables === it.id} onReopen={() => reopen.mutate(it.id)} />
      ))}
    </ul>
  )
}
