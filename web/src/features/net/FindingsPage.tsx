import { useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router'
import { CheckIcon } from 'lucide-react'
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog'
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
  waiting: 'bg-status-warn/10 text-status-warn-text',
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
  const [pending, setPending] = useState<ReadonlySet<string>>(new Set())
  const setBusy = (id: string, on: boolean) => setPending((p) => { const n = new Set(p); if (on) n.add(id); else n.delete(id); return n })
  // mutateAsync, not mutate(…, callbacks): per-call callbacks only fire for the latest call on an instance.
  const fileBug = async (id: string) => {
    setBusy(id, true)
    try { await file.mutateAsync(id); setFocusId(id) } catch { /* the hook toasts the error */ } finally { setBusy(id, false) }
  }
  const filed = useRef(new Map<string, HTMLElement>())
  const [focusId, setFocusId] = useState<string | null>(null)
  useEffect(() => {
    if (focusId && filed.current.get(focusId)) { filed.current.get(focusId)?.focus(); setFocusId(null) }
  }, [focusId, bugs])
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
                <span
                  data-testid={`bug-ticket-link-${b.id}`} tabIndex={-1} ref={(el) => { if (el) filed.current.set(b.id, el); else filed.current.delete(b.id) }}
                  className="inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring md:min-h-8"
                ><CheckIcon className="size-4 text-status-ok-text" aria-hidden />Ticket #{b.ticket} filed</span>
              ) : (
                <Button className="min-h-11 md:min-h-8" data-testid={`bug-ticket-${b.id}`} onClick={() => void fileBug(b.id)} disabled={pending.has(b.id)}>
                  {pending.has(b.id) ? 'Filing…' : 'File ticket'}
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
  const [pending, setPending] = useState<ReadonlySet<string>>(new Set())
  const busy = (id: string) => pending.has(id)
  const setBusy = (id: string, on: boolean) => setPending((p) => { const n = new Set(p); if (on) n.add(id); else n.delete(id); return n })
  const [asking, setAsking] = useState<{ id: string; action: 'confirm' | 'reject' } | null>(null)
  const badges = useRef(new Map<string, HTMLElement>())
  const [focusId, setFocusId] = useState<string | null>(null)
  useEffect(() => {
    if (focusId && badges.current.get(focusId)) { badges.current.get(focusId)?.focus(); setFocusId(null) }
  }, [focusId, items])
  const target = asking ? items.find((d) => d.id === asking.id) : undefined
  const run = async () => {
    if (!asking) return
    const { id, action } = asking
    setAsking(null)
    setBusy(id, true)
    try { await decide.mutateAsync({ id, action }); setFocusId(id) } catch { /* the hook toasts the error */ } finally { setBusy(id, false) }
  }
  return (
    <section data-testid="findings-dead" aria-labelledby="dead-h">
      <h2 id="dead-h" className="mb-3 text-sm font-semibold">Dead code <span className="font-normal text-muted-foreground">({items.length})</span></h2>
      <ul className="grid gap-3">
        {items.map((d) => (
          <li key={d.id} data-testid={`dead-${d.id}`} className="rounded-2xl border bg-card p-4 sm:p-5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <code className="min-w-0 break-all text-sm">{d.file}{d.lines.length ? `:${d.lines.join(', ')}` : ''}</code>
              <span data-testid={`dead-status-${d.id}`} aria-live="polite" tabIndex={-1} ref={(el) => { if (el) badges.current.set(d.id, el); else badges.current.delete(d.id) }} className={`shrink-0 outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-full px-2.5 py-0.5 text-xs font-medium ${STATUS_CLASS[d.status]}`}>{STATUS_LABEL[d.status]}</span>
            </div>
            {d.reason && <p className="mt-2 break-words text-sm text-muted-foreground">{d.reason}</p>}
            {d.status === 'waiting' && (
              <div className="mt-4 flex flex-wrap gap-2">
                <Button className="min-h-11 md:min-h-8" data-testid={`dead-confirm-${d.id}`} disabled={busy(d.id)} onClick={() => setAsking({ id: d.id, action: 'confirm' })}>Confirm</Button>
                <Button variant="outline" className="min-h-11 md:min-h-8" data-testid={`dead-reject-${d.id}`} disabled={busy(d.id)} onClick={() => setAsking({ id: d.id, action: 'reject' })}>Reject</Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      <AlertDialog open={!!asking} onOpenChange={(o) => { if (!o) setAsking(null) }}>
        <AlertDialogContent data-testid="dead-decision-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>{asking?.action === 'reject' ? 'Reject this dead code finding?' : 'Confirm this code as dead?'}</AlertDialogTitle>
            <AlertDialogDescription>
              {asking?.action === 'reject'
                ? <>It reopens <code className="break-all font-mono">{target?.file}</code> as a gap and starts gap work. This cannot be undone here.</>
                : <>You confirm <code className="break-all font-mono">{target?.file}</code> is dead code. This cannot be undone here.</>}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="max-md:h-11" data-testid="dead-decision-cancel">Cancel</AlertDialogCancel>
            <AlertDialogAction variant={asking?.action === 'reject' ? 'destructive' : 'default'} className="max-md:h-11" data-testid="dead-decision-ok" onClick={() => void run()}>
              {asking?.action === 'reject' ? 'Reject' : 'Confirm'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  )
}
