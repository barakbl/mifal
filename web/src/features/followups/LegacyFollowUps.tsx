import { CheckCheckIcon, TicketPlusIcon, XIcon } from 'lucide-react'
import { Hint } from '@/components/hint'
import { Link } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { SaveAsIdeaButton } from '@/features/ideas/SaveAsIdeaButton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { NewFeatureNotice } from './NewFeatureNotice'
import type { FollowUp } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { useFollowUpActions, useFollowUps } from './hooks'
import { TriagedList, TriageStrip, useTriagedView } from './Triage'

function when(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function Item({ item, busy, locked, onTicket, onClose }: { item: FollowUp; busy: boolean; locked: boolean; onTicket: () => void; onClose: () => void }) {
  const repo = useRepoId()
  return (
    <li data-testid="follow-up" className="flex flex-col gap-3 rounded-xl border bg-card p-4 sm:flex-row sm:items-start sm:gap-4">
      <div className="min-w-0 flex-1">
        <p className="font-medium break-words">{item.summary}</p>
        {item.detail && <p className="mt-1 text-sm break-words whitespace-pre-wrap text-muted-foreground">{item.detail}</p>}
        {item.file && (
          <p className="mt-1 font-mono text-xs break-all text-muted-foreground">
            {item.file}{item.line ? `:${item.line}` : ''}
          </p>
        )}
        <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          <time dateTime={item.created_at}>{when(item.created_at)}</time>
          {item.reviewer && <span>{item.reviewer}</span>}
          <Link
            to={repoPath(repo, `/runs/${encodeURIComponent(item.run_ticket)}/${item.run_seq}`)}
            data-testid="follow-up-run"
            className="font-mono underline-offset-2 hover:underline"
          >
            Run #{item.run_ticket}/{item.run_seq}
          </Link>
        </p>
      </div>
      <div className="flex shrink-0 gap-2 max-sm:w-full max-sm:flex-wrap">
        <Button type="button" size="sm" className="max-md:h-11 max-sm:flex-[1_0_auto]" disabled={locked} onClick={onTicket}>
          <TicketPlusIcon /> {busy ? 'Working…' : 'Create ticket'}
        </Button>
        <Hint text="Close without creating a ticket" focusable={false}><Button type="button" size="sm" variant="outline" className="max-md:h-11" disabled={locked} onClick={onClose} aria-label="Close without a ticket">
          <XIcon /> Close
        </Button></Hint>
        <SaveAsIdeaButton text={item.detail ? `${item.summary}\n\n${item.detail}` : item.summary} detail={`run #${item.run_ticket} · follow-up`} />
      </div>
    </li>
  )
}

export default function LegacyFollowUps() {
  const query = useFollowUps()
  const [triaged, setTriaged] = useTriagedView()
  const { close, ticket } = useFollowUpActions()
  const items = query.data ?? []
  const busyId = close.isPending ? close.variables : ticket.isPending ? ticket.variables : null
  return (
    <div className="min-h-dvh max-md:pb-[calc(3.5rem+var(--safe-bottom))]">
      <SiteHeader />
      <main className="mx-auto max-w-4xl px-4 py-8 max-md:pb-[calc(9rem+var(--safe-bottom))] sm:px-6 sm:py-10">
        <NewFeatureNotice toggle="mifal-156-followups-grouped">Grouped Follow-ups is available</NewFeatureNotice>
        <PageHeader title="Follow-ups" description="Nice-to-fix items the reviewers noted but did not block on. Open a ticket for one, or close it." />
        <TriageStrip triaged={triaged} onTriaged={setTriaged} />
        {triaged ? (
          <TriagedList onLeave={() => setTriaged(false)} />
        ) : query.isError ? (
          <LoadError title="Could not load the follow-ups" error={query.error} onRetry={() => void query.refetch()} retrying={query.isFetching} />
        ) : query.isPending ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading follow-ups">
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-24 w-full rounded-xl" />)}
          </div>
        ) : items.length === 0 ? (
          <div data-testid="follow-ups-empty" className="flex flex-col items-center rounded-2xl border border-dashed px-6 py-14 text-center">
            <div className="mb-4 grid size-11 place-items-center rounded-full bg-muted text-muted-foreground"><CheckCheckIcon className="size-5" /></div>
            <h2 className="text-base font-semibold">Nothing pending</h2>
            <p className="mt-1 max-w-sm text-sm text-muted-foreground">Items a reviewer marks as nice to fix show up here.</p>
          </div>
        ) : (
          <ul className="space-y-3">
            {items.map((it) => (
              <Item key={it.id} item={it} busy={busyId === it.id} locked={busyId != null} onTicket={() => ticket.mutate(it.id)} onClose={() => close.mutate(it.id)} />
            ))}
          </ul>
        )}
      </main>
    </div>
  )
}
