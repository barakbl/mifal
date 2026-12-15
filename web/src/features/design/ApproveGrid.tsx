// The Approve step: a card per screen with its screenshot. Approve the ticked ones in one go, see the screens a later
// version reopened, give a reason for a state that was not reached, or mark a screen as not needed (#950).
import { useMemo, useState } from 'react'
import { CheckCircle2Icon, CircleSlashIcon, ImageOffIcon, Loader2Icon, RotateCcwIcon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { DisabledReason } from '@/components/hint'
import { shotUrl } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { type CardFilter, type ScreenCard, approvable, cardsOf, filterCounts, matches, toApprove } from './approveModel'
import { useFinishGate, useScreenApproval, useScreens, useShotOverride } from './hooks'
import { useApproveMany } from './useApproveMany'
import { ReviewBadge } from './ReviewBadge'

const FILTERS: { id: CardFilter; label: string }[] = [
  { id: 'all', label: 'All' }, { id: 'to-approve', label: 'To approve' }, { id: 'reopened', label: 'Reopened' },
  { id: 'no-shot', label: 'No screenshot' }, { id: 'not-needed', label: 'Not needed' },
]

function Thumb({ card, number, option }: { card: ScreenCard; number: number; option: string }) {
  const repo = useRepoId()
  if (!card.file || !card.version) {
    return (
      <div data-testid="card-noshot" className="grid aspect-video place-items-center rounded-md border border-dashed bg-muted/30 text-muted-foreground">
        <span className="flex items-center gap-1.5 text-xs"><ImageOffIcon className="size-4" aria-hidden /> No screenshot</span>
      </div>
    )
  }
  return (
    <img
      src={shotUrl(repo, number, option, card.version, 'desktop', 'light', card.file)} alt={`${card.screen} on desktop`} loading="lazy"
      className={cn('aspect-video w-full rounded-md border bg-muted/30 object-cover object-top', card.kind === 'not-needed' && 'opacity-60')}
    />
  )
}

function ShotFix({ card, number, option, version, locked, onRefine }: {
  card: ScreenCard; number: number; option: string; version: string; locked: string | null; onRefine?: () => void
}) {
  const override = useShotOverride(number, option, version)
  const [reasons, setReasons] = useState<Record<string, string>>({})
  return (
    <ul className="space-y-2">
      {card.missing.map((m) => {
        const key = `${m.screen} · ${m.state}`
        const reason = (reasons[key] ?? '').trim()
        const why = locked ?? (reason === '' ? 'Say why it needs no screenshot.' : null)
        return (
          <li key={key} data-testid="card-missing" className="space-y-1.5 rounded-lg bg-status-warn/10 p-2.5">
            <p className="text-sm font-medium">State “{m.state}” was not reached</p>
            <p className="break-words text-xs text-muted-foreground [overflow-wrap:anywhere]">{m.why}</p>
            <Input
              value={reasons[key] ?? ''} maxLength={500} placeholder="Why it needs no screenshot" aria-label={`Reason for ${key}`}
              onChange={(e) => setReasons((r) => ({ ...r, [key]: e.target.value }))} data-testid="card-override-reason" className="max-md:h-11"
            />
            <div className="flex flex-wrap gap-2">
              <DisabledReason reason={why}>
                <Button
                  size="sm" variant="outline" className="max-md:h-11" data-testid="card-override" disabled={why !== null || override.isPending}
                  onClick={() => override.mutate({ body: { screen: m.screen, state: m.state, reason } })}
                >
                  Override
                </Button>
              </DisabledReason>
              {onRefine && <Button size="sm" variant="ghost" className="max-md:h-11" data-testid="card-fix-refine" onClick={onRefine}>Fix in Refine</Button>}
            </div>
          </li>
        )
      })}
    </ul>
  )
}

export function ApproveGrid({ number, option, version, editable, lockedReason, onRefine }: {
  number: number; option: string
  /** the latest version */
  version: string
  /** the design is open and no job runs */
  editable: boolean
  lockedReason: string | null
  onRefine?: () => void
}) {
  const screensQ = useScreens(number, option)
  const gateQ = useFinishGate(number, option)
  const approval = useScreenApproval(number, option)
  const many = useApproveMany(number, option)
  const [filter, setFilter] = useState<CardFilter>('all')
  const [off, setOff] = useState<ReadonlySet<string>>(new Set())
  const cards = useMemo(() => cardsOf(screensQ.data, gateQ.data), [screensQ.data, gateQ.data])
  const counts = filterCounts(cards)
  const ticked = toApprove(cards, off)
  const shown = cards.filter((c) => matches(c, filter))
  const busy = many.running || approval.isPending
  const approveAllWhy = !editable ? lockedReason : ticked.length === 0 ? 'Tick at least one screen to approve.' : busy ? 'Saving the last change…' : null
  const toggle = (screen: string) => setOff((s) => { const n = new Set(s); if (n.has(screen)) n.delete(screen); else n.add(screen); return n })

  if (screensQ.isPending) return <div className="h-40 animate-pulse rounded-xl bg-muted/40" aria-busy="true" />
  if (screensQ.isError) {
    return (
      <div role="alert" data-testid="approve-error" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-fail-text/30 p-4 text-sm text-status-fail-text">
        <span className="min-w-0 flex-1">{screensQ.error instanceof Error ? screensQ.error.message : 'Could not load the screens.'}</span>
        <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => void screensQ.refetch()}>Retry</Button>
      </div>
    )
  }
  if (cards.length === 0) {
    return (
      <p data-testid="approve-empty" className="rounded-xl border border-dashed p-4 text-sm text-muted-foreground">
        Screens appear once a demo is built and reviewed. Build an option first, then come back here.
      </p>
    )
  }
  const approved = cards.filter((c) => c.kind === 'approved' || c.kind === 'not-needed').length
  return (
    <section aria-label="Approve screens" data-testid="approve-grid" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="min-w-0 flex-1 text-sm text-muted-foreground" data-testid="approve-count">{approved} of {cards.length} screens approved</p>
        <DisabledReason reason={approveAllWhy}>
          <Button className="max-md:h-11 max-md:w-full" data-testid="approve-all" disabled={approveAllWhy !== null} onClick={() => void many.run(ticked)}>
            {many.running ? <Loader2Icon className="animate-spin" /> : <CheckCircle2Icon />} Approve all ({ticked.length} ticked)
          </Button>
        </DisabledReason>
      </div>
      {many.progress && (many.running || many.progress.failed) && (
        <p role="status" data-testid="approve-progress" className={cn('text-sm', many.progress.failed ? 'text-status-fail-text' : 'text-muted-foreground')}>
          {many.progress.failed
            ? `Approved ${many.progress.done} of ${many.progress.total}. “${many.progress.failed}” failed: fix it, then approve the rest.`
            : `Approving ${many.progress.done + 1} of ${many.progress.total}…`}
        </p>
      )}
      <div role="group" aria-label="Filter screens" className="flex gap-1.5 overflow-x-auto pb-1">
        {FILTERS.map((f) => (
          <button
            key={f.id} type="button" data-testid={`filter-${f.id}`} aria-pressed={filter === f.id} onClick={() => setFilter(f.id)}
            className={cn(
              'min-h-11 shrink-0 rounded-full border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring md:min-h-8',
              filter === f.id ? 'border-brand bg-brand/10 font-medium text-brand' : 'text-muted-foreground hover:bg-muted/60',
            )}
          >
            {f.label} <span className="tabular-nums">{counts[f.id]}</span>
          </button>
        ))}
      </div>
      {shown.length === 0 && <p data-testid="approve-filter-empty" className="text-sm text-muted-foreground">No screens in this filter.</p>}
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((c) => {
          const why = !editable ? lockedReason : busy ? 'Saving the last change…' : null
          return (
            <li key={c.screen} data-testid="approve-card" data-kind={c.kind} className={cn('space-y-2 rounded-xl border bg-card p-3', c.kind === 'not-needed' && 'bg-muted/30')}>
              <Thumb card={c} number={number} option={option} />
              <div className="flex flex-wrap items-center gap-2">
                <p className="min-w-0 flex-1 break-words font-medium [overflow-wrap:anywhere]">{c.screen}</p>
                {c.kind === 'approved' && <Badge variant="outline" className="gap-1 text-status-ok-text"><CheckCircle2Icon className="size-3" aria-hidden /> Approved</Badge>}
                {c.kind === 'not-needed' && <Badge variant="outline" className="gap-1 text-muted-foreground"><CircleSlashIcon className="size-3" aria-hidden /> Not needed</Badge>}
                {c.kind === 'no-shot' && <Badge variant="outline" data-testid="badge-noshot" className="gap-1 text-status-warn-text"><ImageOffIcon className="size-3" aria-hidden /> No screenshot</Badge>}
                <ReviewBadge review={c.review} />
                {c.reopenedBy && <Badge variant="outline" data-testid="badge-reopened" className="gap-1 text-status-warn-text"><RotateCcwIcon className="size-3" aria-hidden /> Reopened by {c.reopenedBy}</Badge>}
              </div>
              {c.reopenedBy && (
                <p data-testid="card-banner" className="rounded-md bg-status-warn/10 px-2 py-1.5 text-xs [overflow-wrap:anywhere]">
                  This screen was approved before. {c.reason.replace(/^changed by v\d+:?\s*/i, '') || 'A later version changed how it looks'}. Look again, then approve it.
                </p>
              )}
              {c.kind === 'not-needed' && <p data-testid="card-reason" className="break-words text-xs text-muted-foreground [overflow-wrap:anywhere]">{c.reason || 'Covered by another screen.'}</p>}
              {c.kind === 'to-approve' && c.openItems > 0 && <p className="text-xs text-muted-foreground">{c.openItems} open item{c.openItems === 1 ? '' : 's'} on the list</p>}
              {c.kind === 'no-shot' && <ShotFix card={c} number={number} option={option} version={version} locked={why} onRefine={onRefine} />}
              {approvable(c) && (
                <div className="flex flex-wrap items-center gap-2">
                  <label className="flex min-h-6 flex-1 items-center gap-2 text-sm max-md:min-h-11">
                    <input
                      type="checkbox" checked={!off.has(c.screen)} onChange={() => toggle(c.screen)} data-testid="card-tick" aria-label={`Include ${c.screen} in Approve all`}
                      className="size-4 accent-[var(--brand)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
                    />
                    <span>Include</span>
                  </label>
                  <DisabledReason reason={why}>
                    <Button size="sm" variant="outline" className="max-md:h-11" data-testid="card-approve" disabled={why !== null} onClick={() => approval.mutate({ screen: c.screen })}>
                      Approve
                    </Button>
                  </DisabledReason>
                </div>
              )}
              {c.kind === 'approved' && (
                <DisabledReason reason={why}>
                  <Button size="sm" variant="ghost" className="max-md:h-11" data-testid="card-reopen" disabled={why !== null} onClick={() => approval.mutate({ screen: c.screen, reopen: true })}>
                    <RotateCcwIcon /> Reopen
                  </Button>
                </DisabledReason>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
