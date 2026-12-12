import { useParams } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import type { DeadCode, DeadCodeStatus, SuspectedBug } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { useDecideDeadCode, useFileBugTicket, useNetLoop } from './hooks'
import { NetNav } from './NetNav'

const STATUS_LABEL: Record<DeadCodeStatus, string> = { waiting: 'Waiting for you', confirmed: 'Confirmed dead', rejected: 'Reopened as a gap' }
const STATUS_CLASS: Record<DeadCodeStatus, string> = {
  waiting: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  confirmed: 'bg-muted text-muted-foreground',
  rejected: 'bg-primary/10 text-primary',
}

/** `/r/:repo/net/:issue/findings`: suspected bugs to file as tickets, dead code to confirm or reject (R17 to R19, R33, R34, R46, R47). */
export default function FindingsPage() {
  const repo = useRepoId()
  const issue = Number(useParams().issue)
  const { data, error, refetch, isFetching } = useNetLoop(issue)
  usePageTitle([`Suspected bugs · net #${issue}`, repo])
  return (
    <div className="min-h-dvh" data-screen="findings-page">
      <SiteHeader />
      <main className="mx-auto max-w-3xl px-4 py-8 sm:px-6 sm:py-10">
        <NetNav issue={issue} />
        <PageHeader title={`Suspected bugs and dead code · safety net #${issue}`} description="What the agents found while writing scenarios. File a ticket for a bug; confirm or reject dead code." />
        {error ? <LoadError title="Could not load the findings" error={error} onRetry={() => void refetch()} retrying={isFetching} testId="findings-error" />
          : !data ? <Skeleton className="h-48 w-full rounded-2xl" />
          : <FindingsBody issue={issue} bugs={data.bugs} dead={data.dead_code} />}
      </main>
    </div>
  )
}

function FindingsBody({ issue, bugs, dead }: { issue: number; bugs: SuspectedBug[]; dead: DeadCode[] }) {
  if (bugs.length === 0 && dead.length === 0) {
    return (
      <div data-testid="findings-empty" className="rounded-2xl border bg-card p-6 text-center">
        <h2 className="text-base font-semibold">Nothing to review</h2>
        <p className="mt-1 text-sm text-muted-foreground">No suspected bugs and no dead code so far. Findings show up here as the net grows.</p>
      </div>
    )
  }
  return (
    <div className="grid gap-6">
      {bugs.length > 0 && <BugsSection issue={issue} bugs={bugs} />}
      {dead.length > 0 && <DeadSection issue={issue} items={dead} />}
    </div>
  )
}

function BugsSection({ issue, bugs }: { issue: number; bugs: SuspectedBug[] }) {
  const file = useFileBugTicket(issue)
  return (
    <section data-testid="findings-bugs" aria-labelledby="bugs-h">
      <h2 id="bugs-h" className="mb-3 text-sm font-semibold">Suspected bugs <span className="font-normal text-muted-foreground">({bugs.length})</span></h2>
      <ul className="grid gap-3">
        {bugs.map((b) => (
          <li key={b.id} data-testid={`bug-${b.id}`} className="rounded-2xl border bg-card p-4 sm:p-5">
            <div className="grid gap-2 text-sm">
              <Field label="Scenario" value={b.scenario} />
              <Field label="Observed" value={b.observed} />
              <Field label="Why it looks wrong" value={b.why} />
            </div>
            <div className="mt-4" aria-live="polite">
              {b.ticket != null ? (
                <span data-testid={`bug-ticket-link-${b.id}`} className="inline-flex min-h-11 items-center text-sm font-medium text-primary md:min-h-8">Ticket #{b.ticket} filed</span>
              ) : (
                <Button className="min-h-11 md:min-h-8" data-testid={`bug-ticket-${b.id}`} onClick={() => file.mutate(b.id)} disabled={file.isPending && file.variables === b.id}>
                  {file.isPending && file.variables === b.id ? 'Filing…' : 'File ticket'}
                </Button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Field({ label, value }: { label: string; value: string }) {
  if (!value) return null
  return (
    <div>
      <div className="text-xs font-medium text-muted-foreground">{label}</div>
      <p className="break-words">{value}</p>
    </div>
  )
}

function DeadSection({ issue, items }: { issue: number; items: DeadCode[] }) {
  const decide = useDecideDeadCode(issue)
  const busy = (id: string) => decide.isPending && decide.variables?.id === id
  return (
    <section data-testid="findings-dead" aria-labelledby="dead-h">
      <h2 id="dead-h" className="mb-3 text-sm font-semibold">Dead code <span className="font-normal text-muted-foreground">({items.length})</span></h2>
      <ul className="grid gap-3">
        {items.map((d) => (
          <li key={d.id} data-testid={`dead-${d.id}`} className="rounded-2xl border bg-card p-4 sm:p-5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <code className="min-w-0 break-all text-sm">{d.file}{d.lines.length ? `:${d.lines.join(', ')}` : ''}</code>
              <span data-testid={`dead-status-${d.id}`} aria-live="polite" className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${STATUS_CLASS[d.status]}`}>{STATUS_LABEL[d.status]}</span>
            </div>
            {d.reason && <p className="mt-2 break-words text-sm text-muted-foreground">{d.reason}</p>}
            {d.status === 'waiting' && (
              <div className="mt-4 flex flex-wrap gap-2">
                <Button className="min-h-11 md:min-h-8" data-testid={`dead-confirm-${d.id}`} disabled={busy(d.id)} onClick={() => decide.mutate({ id: d.id, action: 'confirm' })}>Confirm</Button>
                <Button variant="outline" className="min-h-11 md:min-h-8" data-testid={`dead-reject-${d.id}`} disabled={busy(d.id)} onClick={() => decide.mutate({ id: d.id, action: 'reject' })}>Reject</Button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
