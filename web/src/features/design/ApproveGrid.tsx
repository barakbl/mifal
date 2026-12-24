// The Approve step: a card per screen with its screenshot. Approve the ticked ones in one go, see the screens a later
// version reopened, give a reason for a state that was not reached, or mark a screen as not needed (#950).
import { useEffect, useMemo, useRef, useState } from 'react'
import { CheckCircle2Icon, CircleSlashIcon, ImageOffIcon, Loader2Icon, RotateCcwIcon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { DisabledReason } from '@/components/hint'
import { shotUrl } from '@/lib/api/client'
import type { Pin } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { type CardFilter, type ScreenCard, approvable, approvedTotal, approveNotice, cardsOf, failLine, filterCounts, matches, sameScreen, startWhy, toApprove, unknownScreenPins } from './approveModel'
import { ApproveNotice, RunReviewButton, TakeShotsButton } from './ApproveNotice'
import { type DropLists, DropDialog } from './DropDialog'
import { ApplyFirst, DroppedLine } from './DropNotices'
import { ReopenApplyConfirm } from './ReopenApplyConfirm'
import { useApplyChanges, useDecideFinding, useFinishGate, usePatchPin, useScreenApproval, useScreens, useShotOverride, useUndoDrop } from './hooks'
import { useApproveMany } from './useApproveMany'
import { ReviewBadge } from './ReviewBadge'
import { ScreenChanges } from './ScreenChanges'
import { UnknownScreenChanges } from './UnknownScreenChanges'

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

function ShotFix({ card, number, option, version, locked, taking, onRefine }: {
  card: ScreenCard; number: number; option: string; version: string; locked: string | null; taking: boolean; onRefine?: () => void
}) {
  const override = useShotOverride(number, option, version)
  const [reasons, setReasons] = useState<Record<string, string>>({})
  // the version has no screenshots at all: nothing to override yet (the notice above says what to do)
  if (card.missing.length === 0) {
    return <p data-testid="card-noshot-yet" className="text-xs text-muted-foreground">{taking ? 'Taking the screenshots…' : 'No screenshot yet.'}</p>
  }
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

export function ApproveGrid({ number, option, version, editable, lockedReason, onRefine, pins = [], filterRequest = null, onShow, paused = false, label = '' }: {
  number: number; option: string
  /** the latest version */
  version: string
  /** the design is open and no job runs */
  editable: boolean
  lockedReason: string | null
  onRefine?: () => void
  /** the changes on the list (the open ones are shown on their screen's card) */
  pins?: Pin[]
  /** show this filter, again on each new nonce (the "Fix ›" links) */
  filterRequest?: { filter: CardFilter; nonce: number } | null
  /** jump to a change in Refine */
  onShow?: (pin: Pin) => void
  /** the run budget is used up: a review cannot start */
  paused?: boolean
  /** how the notice names the option ("Option C") */
  label?: string
}) {
  const screensQ = useScreens(number, option)
  const gateQ = useFinishGate(number, option)
  const approval = useScreenApproval(number, option)
  const many = useApproveMany(number, option)
  const decide = useDecideFinding(number, option, version)
  const patchPin = usePatchPin(number, option, version)
  const apply = useApplyChanges(number, option)
  const undo = useUndoDrop(number, option)
  /** the approval waiting for the owner's answer on what to do with open changes: the screens with changes and the clean ones */
  const [asking, setAsking] = useState<{ withChanges: string[]; clean: string[] } | null>(null)
  const [filter, setFilter] = useState<CardFilter>(filterRequest?.filter ?? 'all')
  const requested = filterRequest?.nonce ?? null
  const lastNonce = useRef(requested)
  useEffect(() => {
    if (requested === lastNonce.current) return
    lastNonce.current = requested
    if (filterRequest) setFilter(filterRequest.filter)
  }, [requested, filterRequest])
  const [off, setOff] = useState<ReadonlySet<string>>(new Set())
  const [on, setOn] = useState<ReadonlySet<string>>(new Set())
  const cards = useMemo(() => cardsOf(screensQ.data, gateQ.data), [screensQ.data, gateQ.data])
  const counts = filterCounts(cards)
  const ticked = toApprove(cards, off, on)
  const approvedCount = approvedTotal(cards)
  const openOn = (screen: string) => pins.filter((p) => (p.status === 'proposed' || p.status === 'approved') && sameScreen(p.screen ?? '', screen))
  const shown = cards.filter((c) => matches(c, filter))
  const busy = many.running || approval.isPending
  // the notice's reason comes first: a review is a studio job too, so "A job is running" would hide it
  const notice = approveNotice(screensQ.data)
  const taking = screensQ.data?.shots_status === 'running'
  const approveAllWhy = notice?.offReason ?? (!editable ? lockedReason : ticked.length === 0 ? 'Tick at least one screen to approve.' : busy ? 'Saving the last change…' : null)
  const failed = many.progress?.failed ?? null
  const failedCard = failed === null ? undefined : cards.find((c) => c.screen === failed)
  // under the line that stays: the buttons that fix a missing screenshot, once the list says that is the problem
  const fixShots = !many.running && failedCard?.kind === 'no-shot' && !taking && notice?.reviewRunning !== true
  const applyWhy = !editable ? lockedReason : apply.isPending ? 'Applying…' : null
  // approve these screens: the ones with open changes ask first (the full list, drop or carry), the others go straight through
  const start = (screens: string[]) => {
    const withChanges = screens.filter((s) => (cards.find((c) => c.screen === s)?.openItems ?? 0) > 0)
    if (withChanges.length === 0) void many.run(screens)
    else setAsking({ withChanges, clean: screens.filter((s) => !withChanges.includes(s)) })
  }
  const askingNow = asking && {
    withChanges: asking.withChanges.filter((s) => cards.some((c) => c.screen === s && approvable(c) && c.openItems > 0)),
    clean: asking.clean.filter((s) => cards.some((c) => c.screen === s && approvable(c))),
  }
  const confirmDrop = async (mode: 'drop' | 'carry', lists: DropLists) => {
    if (!askingNow) return
    const extra = Object.fromEntries(Object.entries(lists).map(([screen, ids]) => [screen, mode === 'drop' ? { drop: ids } : { carry: ids }]))
    if (await many.run([...askingNow.clean, ...askingNow.withChanges], extra)) setAsking(null)
  }
  const flip = (set: ReadonlySet<string>, screen: string) => { const n = new Set(set); if (n.has(screen)) n.delete(screen); else n.add(screen); return n }
  const toggle = (c: ScreenCard) => (c.openItems > 0 ? setOn((s) => flip(s, c.screen)) : setOff((s) => flip(s, c.screen)))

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
      <p id="approve-screens" data-testid="approve-empty" className="scroll-mt-24 rounded-xl border border-dashed p-4 text-sm text-muted-foreground">
        Screens appear once a demo is built and reviewed. Build an option first, then come back here.
      </p>
    )
  }
  const approved = cards.filter((c) => c.kind === 'approved' || c.kind === 'not-needed').length
  const startOff = startWhy(editable, lockedReason, paused)
  return (
    <section id="approve-screens" aria-label="Approve screens" data-testid="approve-grid" className="scroll-mt-24 space-y-3">
      {notice && (
        <ApproveNotice
          number={number} option={option} version={version} label={label || `Option ${option.toUpperCase()}`} notice={notice}
          editable={editable} lockedReason={lockedReason} paused={paused} ticked={ticked.length} approveWhy={approveAllWhy}
          onApproveWithout={() => start(ticked)}
        />
      )}
      {approvedCount > 0 && (
        <ApplyFirst count={approvedCount} why={applyWhy} pending={apply.isPending} onApply={() => apply.mutate(version, { onSuccess: () => onRefine?.() })} />
      )}
      <ReopenApplyConfirm ask={apply.ask} pending={apply.isPending} onConfirm={() => apply.confirmReopen({ onSuccess: () => onRefine?.() })} onCancel={apply.cancelReopen} />
      {screensQ.data?.dropped && (
        <DroppedLine dropped={screensQ.data.dropped} why={!editable ? lockedReason : null} pending={undo.isPending} onUndo={() => undo.mutate(screensQ.data!.dropped!.batch)} />
      )}
      <div className="flex flex-wrap items-center gap-2">
        <p className="min-w-0 flex-1 text-sm text-muted-foreground" data-testid="approve-count">{approved} of {cards.length} screens approved</p>
        <DisabledReason reason={approveAllWhy}>
          <Button
            className="max-md:h-11 max-md:w-full" data-testid="approve-all"
            variant={approvedCount > 0 || (notice?.unreviewed && !notice.reviewRunning) ? 'outline' : 'default'}
            disabled={approveAllWhy !== null} onClick={() => start(ticked)}
          >
            {many.running ? <Loader2Icon className="animate-spin" /> : <CheckCircle2Icon />} Approve all ({ticked.length} ticked)
          </Button>
        </DisabledReason>
      </div>
      <UnknownScreenChanges
        pins={unknownScreenPins(pins)} choices={cards.map((c) => c.screen)} editable={editable} busy={patchPin.isPending}
        onChoose={(p, screen) => patchPin.mutate({ id: p.id, body: { screen } })}
      />
      {many.progress && (many.running || many.progress.failed) && (
        <div className="space-y-2">
          <p role="status" data-testid="approve-progress" className={cn('break-words text-sm [overflow-wrap:anywhere]', many.progress.failed ? 'text-status-fail-text' : 'text-muted-foreground')}>
            {many.progress.failed ? failLine(many.progress) : `Approving ${many.progress.done + 1} of ${many.progress.total}…`}
          </p>
          {fixShots && (
            <div data-testid="approve-fail-actions" className="flex flex-wrap items-center gap-2">
              <TakeShotsButton number={number} option={option} version={version} why={editable ? null : lockedReason} />
              {screensQ.data?.shots_status !== 'ok' && <RunReviewButton number={number} option={option} version={version} why={startOff} />}
            </div>
          )}
        </div>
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
          const why = notice?.reviewRunning ? notice.offReason : !editable ? lockedReason : busy ? 'Saving the last change…' : null
          return (
            <li key={c.screen} data-testid="approve-card" data-kind={c.kind} className={cn('space-y-2 rounded-xl border bg-card p-3', c.kind === 'not-needed' && 'bg-muted/30')}>
              <Thumb card={c} number={number} option={option} />
              <div className="flex flex-wrap items-center gap-2">
                <p data-testid="card-name" className="min-w-0 flex-1 basis-40 font-medium [overflow-wrap:anywhere]">{c.screen}</p>
                <span data-testid="card-badges" className="flex min-w-0 max-w-full flex-wrap items-center gap-2 empty:hidden">
                {c.kind === 'approved' && <Badge variant="outline" className="gap-1 text-status-ok-text"><CheckCircle2Icon className="size-3" aria-hidden /> Approved</Badge>}
                {c.kind === 'not-needed' && <Badge variant="outline" className="gap-1 text-muted-foreground"><CircleSlashIcon className="size-3" aria-hidden /> Not needed</Badge>}
                {c.kind === 'no-shot' && <Badge variant="outline" data-testid="badge-noshot" className="gap-1 text-status-warn-text"><ImageOffIcon className="size-3" aria-hidden /> No screenshot</Badge>}
                <ReviewBadge review={c.review} />
                {c.reopenedBy && <Badge variant="outline" data-testid="badge-reopened" className="gap-1 text-status-warn-text"><RotateCcwIcon className="size-3" aria-hidden /> Reopened by {c.reopenedBy}</Badge>}
                </span>
              </div>
              {c.reopenedBy && (
                <p data-testid="card-banner" className="rounded-md bg-status-warn/10 px-2 py-1.5 text-xs [overflow-wrap:anywhere]">
                  This screen was approved before. {c.reason.replace(/^changed by v\d+:?\s*/i, '') || 'A later version changed how it looks'}. Look again, then approve it.
                </p>
              )}
              {c.kind === 'not-needed' && <p data-testid="card-reason" className="break-words text-xs text-muted-foreground [overflow-wrap:anywhere]">{c.reason || 'Covered by another screen.'}</p>}
              {approvable(c) && c.openItems > 0 && (
                <ScreenChanges
                  count={c.openItems} pins={openOn(c.screen)} editable={editable} busy={decide.isPending}
                  onReject={(p, reason) => decide.mutate({ id: p.id, body: { action: 'reject', reason } }, { onSuccess: () => void screensQ.refetch() })}
                  onShow={(p) => onShow?.(p)}
                />
              )}
              {c.kind === 'no-shot' && <ShotFix card={c} number={number} option={option} version={version} locked={why} taking={taking} onRefine={onRefine} />}
              {approvable(c) && (
                <div className="flex flex-wrap items-center gap-2">
                  <label className="flex min-h-6 flex-1 items-center gap-2 text-sm max-md:min-h-11">
                    <input
                      type="checkbox" checked={c.approvedItems === 0 && (c.openItems > 0 ? on.has(c.screen) : !off.has(c.screen))} disabled={c.approvedItems > 0}
                      onChange={() => toggle(c)} data-testid="card-tick" aria-label={`Include ${c.screen} in Approve all`}
                      className="size-4 accent-[var(--brand)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
                    />
                    <span>{c.approvedItems > 0 ? 'Apply its approved changes first' : c.openItems > 0 ? 'Include (asks what to do with its changes)' : 'Include'}</span>
                  </label>
                  <DisabledReason reason={why}>
                    {c.openItems > 0 ? (
                      <Button
                        size="sm" variant="outline" className="max-md:h-11" data-testid="card-approve-anyway" disabled={why !== null}
                        onClick={() => start([c.screen])}
                      >
                        Approve anyway
                      </Button>
                    ) : (
                      <Button size="sm" variant="outline" className="max-md:h-11" data-testid="card-approve" disabled={why !== null} onClick={() => void many.run([c.screen])}>
                        Approve
                      </Button>
                    )}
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
      {askingNow && askingNow.withChanges.length > 0 && (
        <DropDialog
          number={number} open onOpenChange={(o) => { if (!o) setAsking(null) }} screens={askingNow.withChanges.map((s) => ({ screen: s, openItems: cards.find((c) => c.screen === s)?.openItems ?? 0 }))}
          pins={pins} moved={many.moved} busy={many.running} onConfirm={(mode, lists) => void confirmDrop(mode, lists)}
        />
      )}
    </section>
  )
}
