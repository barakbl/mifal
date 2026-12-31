import { Hint } from '@/components/hint'
import { AuthorNote } from '@/features/owner/AuthorNote'
import { memo, useState, type CSSProperties, type HTMLAttributes, type Ref } from 'react'
import { Link } from 'react-router'
import { repoPath, useOptionalRepoId } from '@/lib/repo'
import { stepTimeLabel } from '@/features/review/stepTime'
import { Loader2Icon, BanIcon, CheckIcon, CircleHelpIcon, HourglassIcon, RepeatIcon, ExternalLinkIcon, FlaskConicalIcon, HandIcon, LockIcon, CircleCheckBigIcon, GitMergeIcon, GitPullRequestIcon, LayersIcon, MessageSquareReplyIcon, PaletteIcon, RotateCcwIcon, SendIcon, ShieldCheckIcon, TriangleAlertIcon, XIcon } from 'lucide-react'
import { StatusDot } from '@/components/run-status'
import { Button, buttonVariants } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useRunProgress } from '@/lib/api/stepProgress'
import type { BoardCard, BoardColumn, BranchStatus } from '@/lib/api/types'
import { elapsedMs, formatCost, formatDuration, formatRelative, useNow } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { NetCardBody } from '@/features/net/NetCardBody'
import { RiskBadge } from '@/features/review/RiskBadge'
import { formatWaiting, reviewBadgeText } from '@/features/review/lib'
import { CardMenu } from './CardMenu'
import { StepProgress } from '@/features/runs/StepProgress'
import { MergeStep } from './MergeStep'
import { CardVerifyBlock } from './prodVerify'
import { PendingSpinner } from './PendingSpinner'
import { isStackedDetail } from './mergeLine'
import { MERGE_TONE, isDecisionHold, canRetryMerge, canSendBackFromMerge, mergeBadge } from './merge'
import { useBoardCtx } from './context'
import { CardModelChip } from '@/features/modelpicker/ModelChip'
import { CarriedNote } from './CarriedNote'
import { ManagerNote } from './ManagerNote'
import { InspectorHold, InspectorSuggestionBadge, LaneHold, StackBadge, FinalPrRow, StackSection, UmbrellaModeBadge } from './stack'
import { blockerLabel, canMarkReviewed, failReason, isDraggable, isMifalLabel, sendBackBlock } from './lib'

const MAX_LABELS = 3

function Elapsed({ startedAt, waitedMs = 0 }: { startedAt: string | null; waitedMs?: number }) {
  const now = useNow(true)
  const ms = elapsedMs(startedAt, null, now)
  return <span className="tabular-nums">{formatDuration(ms == null ? null : Math.max(0, ms - waitedMs))}</span>
}

/** "waiting 3d", re-rendered every 30 s. */
function Waiting({ since }: { since: string | null }) {
  const now = useNow(true, 30_000)
  return <span className="tabular-nums" data-testid="review-waiting">{formatWaiting(since, now)}</span>
}

export function BlockedBy({ card, repo }: { card: BoardCard; repo: string | null | undefined }) {
  const blockers = card.blocked_by ?? []
  return (
    <div data-testid={`blocked-by-${card.number}`} className="flex flex-wrap items-center gap-x-1.5 gap-y-1 px-3 pb-3 text-[11px] text-muted-foreground">
      <span className="inline-flex items-center gap-1 font-medium text-status-warn-text">
        <BanIcon className="size-3" aria-hidden /> Blocked by
      </span>
      {blockers.map((b) => {
        const label = blockerLabel(b, repo)
        return (
          <span key={`${b.repo}#${b.number}`} className="flex min-w-0 max-w-full">
            <Hint className="min-w-0" text={b.title ? `${b.title} (${b.repo}#${b.number})` : `${b.repo}#${b.number}`} focusable={false}><a
              href={b.url}
              target="_blank"
              rel="noreferrer noopener"
              aria-label={b.title ? `Blocked by ${label}: ${b.title}` : undefined}
              data-testid={`blocker-${card.number}-${b.repo}-${b.number}`}
              className="inline-flex min-h-5 min-w-0 max-w-full items-baseline rounded px-0.5 underline-offset-2 hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none max-md:min-h-8 max-md:px-1.5"
            >
              <span className="shrink-0 font-mono">{label}</span>
              {b.title && <span className="min-w-0 truncate" data-testid="blocker-title">{'\u00a0·\u00a0'}{b.title}</span>}
            </a></Hint>
          </span>
        )
      })}
    </div>
  )
}

function Avatar({ login }: { login: string | null }) {
  const initial = (login ?? '?').charAt(0).toUpperCase()
  return (
    <Hint focusable={false} text={login ?? 'Unknown author'}>
      <span
        aria-label={login ? `Author ${login}` : 'Unknown author'}
        role="img"
        className="grid size-5 shrink-0 place-items-center rounded-full bg-muted text-[10px] font-semibold text-muted-foreground ring-1 ring-border"
      >
        {initial}
      </span>
    </Hint>
  )
}

/** Status labels the card already says: the column (queued, running, done, failed, waiting for input), the risk badge
 * and the board itself (the workflow's claim). Hidden on cards to keep them calm; the issue sheet shows them all. */
const STATUS_LABELS = new Set(['mifal:ready', 'mifal:in-progress', 'mifal:done', 'mifal:failed', 'mifal:needs-input'])
const isStatusLabel = (label: string) => {
  const l = label.toLowerCase()
  return STATUS_LABELS.has(l) || l.startsWith('mifal:risk:') || l.startsWith('mifal:wf:')
}

export function Labels({ labels: all, className, showStatus = false }: { labels: string[]; className?: string; showStatus?: boolean }) {
  const labels = showStatus ? all : all.filter((l) => !isStatusLabel(l))
  if (labels.length === 0) return null
  // mifal progress labels first: they are the useful signal on a board of mifal work
  const sorted = [...labels].sort((a, b) => Number(isMifalLabel(b)) - Number(isMifalLabel(a)))
  const shown = sorted.slice(0, MAX_LABELS)
  const hidden = sorted.slice(MAX_LABELS)
  return (
    <ul className={cn('flex min-w-0 flex-wrap gap-1', className)} aria-label="Labels">
      {shown.map((l) => (
        <li
          key={l}
          className={cn(
            'max-w-full truncate rounded-full px-1.5 py-px text-[11px] leading-4 font-medium',
            isMifalLabel(l) ? 'bg-brand/10 text-brand ring-1 ring-brand/20 ring-inset' : 'bg-muted text-muted-foreground',
          )}
        ><Hint focusable={false} className="block min-w-0 truncate" text={l}>
          {l}
        </Hint></li>
      ))}
      {hidden.length > 0 && (
        <li className="rounded-full bg-muted px-1.5 py-px text-[11px] leading-4 text-muted-foreground"><Hint focusable={false} text={hidden.join(', ')}>
          +{hidden.length}
        </Hint></li>
      )}
    </ul>
  )
}

const BRANCH_STYLE = (b: BranchStatus): { glyph: React.ReactNode; tone: string; text: string } => {
  if (b.status === 'succeeded') {
    return b.verdict === 'request_changes'
      ? { glyph: <TriangleAlertIcon className="size-3" />, tone: 'text-status-warn-text', text: 'requested changes' }
      : { glyph: <CheckIcon className="size-3" />, tone: 'text-status-ok-text', text: 'approved' }
  }
  if (b.status === 'running') return { glyph: <StatusDot status="running" />, tone: 'text-status-active-text', text: 'running' }
  if (b.status === 'failed') return { glyph: <XIcon className="size-3" />, tone: 'text-status-fail-text', text: 'failed' }
  if (b.status === 'cancelled' || b.status === 'interrupted') return { glyph: <XIcon className="size-3" />, tone: 'text-muted-foreground', text: b.status }
  return { glyph: <span aria-hidden className="size-1 rounded-full bg-current" />, tone: 'text-muted-foreground', text: 'waiting' }
}

/** `code ✓  ui ●  ux ✓  sec ·` */
function Branches({ branches }: { branches: BranchStatus[] }) {
  if (branches.length === 0) return null
  return (
    <ul className="flex flex-wrap gap-x-2.5 gap-y-1" aria-label="Parallel branches">
      {branches.map((b) => {
        const s = BRANCH_STYLE(b)
        const short = b.name.split(/\s+/)[0].slice(0, 8).toLowerCase()
        return (
          <Tooltip key={b.node_id}>
            <TooltipTrigger
              render={<li tabIndex={-1} className={cn('inline-flex items-center gap-1 text-xs', s.tone)} aria-label={`${b.name}: ${s.text}`} />}
            >
              <span className="text-foreground/80">{short}</span>
              <span className="grid size-3 place-items-center">{s.glyph}</span>
            </TooltipTrigger>
            <TooltipContent>{b.name} · {s.text}</TooltipContent>
          </Tooltip>
        )
      })}
    </ul>
  )
}

// Each explanation is a Hint on its chip: a tooltip on hover, a long-press on a phone (docs/navigation.md). No line of text on the card.
const NEEDS_WORKFLOW_TITLE = 'It carries a trigger label, but no workflow could be chosen. Send it to Ready on a workflow.'
const UMBRELLA_TITLE = 'An umbrella never runs. Move it to Ready to queue its sub-tickets.'
const UMBRELLA_TRACKING_TITLE = 'An umbrella never runs. Its sub-tickets are queued; it closes with a summary when all are closed.'

/** #303: the running test step of a card, one line (counts, or the wait for a check slot). Nothing without a live test step. */
function CardProgress({ run }: { run: NonNullable<BoardCard['run']> }) {
  const progress = useRunProgress(run.ticket, run.seq, run.progress)
  const now = useNow(true, 5000)
  if (!progress) return null
  return <StepProgress compact label="Tests" startedAt={run.started_at} now={now} estimateMs={null} progress={progress} />
}

/** Tickets that change the same code: each #N links to the other ticket; the explanation is a hint (tap on a phone). Outside the card button: a link must not sit in a button. */
function Overlaps({ card }: { card: BoardCard }) {
  const overlaps = card.overlaps ?? []
  if (overlaps.length === 0) return null
  return (
    <div className="px-3 pb-3">
      <Hint text="Another open ticket changes the same code. See the plan for details.">
        <span
          data-testid={`overlap-${card.number}`}
          aria-label={`Overlaps with tickets ${overlaps.map((n) => `#${n}`).join(', ')}`}
          role="group"
          className="inline-flex w-fit items-center gap-1 rounded-full bg-status-warn/8 px-1.5 py-px text-[11px] font-medium text-status-warn-text ring-1 ring-status-warn/25 ring-inset"
        >
          <span aria-hidden>overlaps </span>
          {overlaps.map((n, i) => (
            <span key={n}>
              {i > 0 && ', '}
              <a
                href={card.url.replace(/\/\d+$/, `/${n}`)}
                target="_blank"
                rel="noreferrer noopener"
                data-testid={`overlap-link-${card.number}-${n}`}
                className="underline underline-offset-2 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
              >
                #{n}
              </a>
            </span>
          ))}
        </span>
      </Hint>
    </div>
  )
}

interface IssueCardViewProps {
  card: BoardCard
  column: BoardColumn | undefined
  /** drag affordances */
  dragging?: boolean
  overlay?: boolean
  dragRef?: Ref<HTMLDivElement>
  dragProps?: HTMLAttributes<HTMLButtonElement>
  style?: CSSProperties
}

/** The umbrella chip's count: run as one counts the sub-tickets in the branch ("6/6 in branch", "6/6 merged" after the final PR merged). */
function umbrellaCount(card: BoardCard): string {
  if (card.umbrella_mode === 'integrated' && card.branch_total != null) {
    return `${card.branch_done ?? 0}/${card.branch_total} ${card.final_pr?.state === 'merged' ? 'merged' : 'in branch'}`
  }
  return `Tracking ${card.sub_done ?? 0}/${card.sub_total ?? 0}`
}

/** A step of a lane (#1582): "Step 2 of lane #123". The lane's ticket builds it; the link opens that ticket. */
function LaneLine({ card }: { card: BoardCard }) {
  const ctx = useBoardCtx()
  const lane = card.lane!
  return (
    <div data-testid={`lane-${card.number}`} className="px-3 pb-3 text-xs break-words text-muted-foreground">
      Step {lane.step} of lane{' '}
      <button
        type="button"
        data-testid="lane-open"
        onClick={(e) => { e.stopPropagation(); ctx.openIssue?.(lane.ticket) }}
        className="inline-flex items-center rounded-sm font-medium text-brand underline-offset-2 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none max-md:min-h-11 max-md:px-1"
      >
        #{lane.ticket}
      </button>
    </div>
  )
}

/** An autonomous umbrella (#1535): "31 of 43 promises", and "Your turn" when the result waits for the owner. */
function AutonomousLine({ card }: { card: BoardCard }) {
  const a = card.autonomous!
  return (
    <div data-testid={`autonomous-${card.number}`} className="flex flex-wrap items-center gap-x-2 gap-y-1 px-3 pb-3 text-xs">
      <span className="min-w-0 break-words text-muted-foreground" data-testid="autonomous-promises">
        {a.promises_total != null ? `${a.promises_met ?? 0} of ${a.promises_total} promises` : 'Contract is being written'}
      </span>
      {a.on_hold && (
        <span data-testid="autonomous-on-hold" className="rounded-full bg-muted px-2 py-0.5 font-medium text-muted-foreground ring-1 ring-border ring-inset">On hold</span>
      )}
      {a.your_turn && (
        <span data-testid="autonomous-your-turn" className="rounded-full bg-status-warn/15 px-2 py-0.5 font-medium text-status-warn-text ring-1 ring-status-warn/30 ring-inset">Your turn</span>
      )}
    </div>
  )
}

/** Presentational card (used in columns and in the drag overlay). */
export const IssueCardView = memo(function IssueCardView({ card, column, dragging, overlay, dragRef, dragProps, style }: IssueCardViewProps) {
  const ctx = useBoardCtx()
  const repo = useOptionalRepoId()
  const [pendingReady, setPendingReady] = useState(false)
  // the card button and the card menu share one in-flight guard (hooks.ts)
  const markingReady = pendingReady || (ctx.actions?.markingReady?.has(card.number) ?? false)
  const run = card.run
  const running = run?.status === 'running'
  const isFailed = column?.kind === 'failed'
  const isDone = column?.kind === 'done'
  const isReview = column?.kind === 'review'
  const review = run?.review ?? null
  const canDrag = ctx.dnd && isDraggable(column, card)
  const feedback = run?.kind === 'feedback' || card.feedback_pending
  const mergeFailed = card.merge_state === 'merge_failed' || card.merge_state === 'sha_mismatch'
  const open = () => {
    if (mergeFailed && card.merge_run_seq != null) {
      // the run that owns the failed merge stage, at its Merge section
      ctx.openCard(card.number, { ticket: String(card.number), seq: card.merge_run_seq }, '#merge')
    } else if (card.autonomous?.run_seq != null) {
      // an autonomous umbrella: its own run is its page, not the latest gate run
      ctx.openCard(card.number, { ticket: String(card.number), seq: card.autonomous.run_seq })
    } else {
      ctx.openCard(card.number, run && run.kind !== 'explore' ? { ticket: run.ticket, seq: run.seq } : null)
    }
  }

  return (
    <div
      ref={dragRef}
      style={style}
      data-testid={overlay ? `drag-overlay-${card.number}` : `card-${card.number}`}
      data-column={card.column}
      data-card-number={overlay ? undefined : card.number}
      data-dragging={dragging || undefined}
      className={cn(
        'group/card relative rounded-lg border bg-card shadow-[var(--shadow-card)] transition-[box-shadow,border-color,opacity] duration-150 hover:border-foreground/20 hover:shadow-[var(--shadow-card-hover)] has-[button:focus-visible]:border-ring has-[button:focus-visible]:ring-3 has-[button:focus-visible]:ring-ring/40',
        // a card that waits for the owner is rendered in full: skipped, it would be 96 px tall until its column scrolls into view, then jump and move the cards under a tap
        !review && '[content-visibility:auto] [contain-intrinsic-size:auto_96px]',
        running && 'border-status-active/30',
        dragging && 'opacity-40',
        overlay && 'rotate-2 cursor-grabbing shadow-xl ring-1 ring-foreground/10 [content-visibility:visible]',
      )}
    >
      <button
        type="button"
        onClick={open}
        aria-label={`Open #${card.number}: ${card.title}`}
        {...dragProps}
        className={cn(
          'flex w-full min-w-0 flex-col gap-2 rounded-lg p-3 text-left outline-none md:touch-manipulation',
          canDrag && 'md:cursor-grab md:active:cursor-grabbing',
        )}
      >
        {/* the first two lines leave room for the absolutely positioned menu button */}
        <span className="flex min-h-5 flex-wrap items-center gap-x-1.5 gap-y-1 pr-7 text-xs text-muted-foreground max-md:pr-10">
          <span className="font-mono font-medium">#{card.number}</span>
          {feedback && (
            <span className="inline-flex items-center gap-1 rounded-full bg-status-warn/12 px-1.5 py-px text-[11px] font-medium text-status-warn-text ring-1 ring-status-warn/25 ring-inset">
              <MessageSquareReplyIcon className="size-3" aria-hidden /> PR feedback
            </span>
          )}
          {card.needs_workflow && (
            <Hint focusable={false} text={NEEDS_WORKFLOW_TITLE}><span
              data-testid={`needs-workflow-${card.number}`}
              className="inline-flex items-center gap-1 rounded-full bg-status-warn/12 px-1.5 py-px text-[11px] font-medium text-status-warn-text ring-1 ring-status-warn/25 ring-inset"
            >
              <CircleHelpIcon className="size-3" aria-hidden /> needs a workflow
            </span></Hint>
          )}
          {card.workflow_id && column?.kind === 'backlog' && (
            <Hint focusable={false} text={"Claimed by this workflow"}><span
              data-testid={`claimed-${card.number}`}
              className="inline-flex items-center gap-1 rounded-full bg-brand/10 px-1.5 py-px text-[11px] font-medium text-brand ring-1 ring-brand/20 ring-inset"
            >
              <LockIcon className="size-3" aria-hidden /> claimed
            </span></Hint>
          )}
          {card.merge_state && card.merge_state !== 'unknown' && (() => {
            const badge = mergeBadge({ ...card, merge_state: card.merge_state })
            return (
            <Hint focusable={false} text={card.merge_reviewed && card.merge_state === 'needs_review'
                ? 'Reviewed: the next merge run merges it'
                : card.merge_state === 'resolving'
                  ? 'The Coder is merging the base branch in; queued tasks wait until this PR is merged'
                  : card.merge_detail
                    ? card.merge_detail
                    : badge.label.startsWith('Queued')
                      ? 'Waiting in the merge line: it merges when the tickets ahead are done'
                      : card.merge_state === 'merging'
                        ? 'Merge in progress: rebase, targeted tests, then the GitHub checks'
                        : 'From the last merge run'}><span
              data-testid={`merge-state-${card.number}`}
              data-state={card.merge_state}
              className={cn(
                'inline-flex max-w-full shrink-0 items-center gap-1 rounded-full px-1.5 py-px text-[11px] font-medium whitespace-nowrap ring-1 ring-inset',
                MERGE_TONE[badge.tone],
              )}
            >
              {badge.busy ? <PendingSpinner /> : <GitMergeIcon className="size-3 shrink-0" aria-hidden />}
              <span className="truncate" aria-hidden>{badge.label}</span>
              <span className="sr-only">{badge.aria}</span>
            </span></Hint>
            )
          })()}
          {run?.risk && <RiskBadge risk={run.risk} effective={run.risk_effective} testId={`risk-${card.number}`} />}
          {run?.attempt_label && (
            <span className="rounded-full bg-status-warn/12 px-1.5 py-px text-[11px] font-medium text-status-warn-text ring-1 ring-status-warn/25 ring-inset">
              {run.attempt_label}
            </span>
          )}
          {card.low_priority && (
            <Hint focusable={false} text="Low priority: it waits behind the other tickets in Ready"><span
              data-testid={`low-priority-${card.number}`}
              className="inline-flex items-center rounded-full bg-muted px-1.5 py-px text-[11px] font-medium text-muted-foreground ring-1 ring-border ring-inset"
            >
              Low priority
            </span></Hint>
          )}
        </span>
        <span className="line-clamp-2 text-[13px] leading-[1.35] font-medium break-words text-card-foreground max-md:pr-8">{card.title}</span>
        {run?.step_time && (
          <span data-testid={`step-time-${card.number}`} className="flex items-center gap-1.5 text-[12px] leading-[1.35] break-words text-muted-foreground">
            <HourglassIcon className="size-3 shrink-0" aria-hidden /> {run.step_time.node_name}: {stepTimeLabel(run.step_time)}{run.step_time.waiting ? ', waits for you' : run.step_time.asking ? ', asks for time' : ''}
          </span>
        )}
        {run?.ci && (
          <span data-testid={`ci-line-${card.number}`} role="status" className="flex items-center gap-1.5 text-[12px] leading-[1.35] break-words text-muted-foreground">
            <span aria-hidden className="inline-flex"><PendingSpinner /></span> {run.ci}
          </span>
        )}
        {(card.merge_state === 'base_red' || (card.merge_state === 'merging' && card.merge_detail?.includes('Paused: main is red'))) && (
          <span data-testid={`merge-paused-${card.number}`} className="text-[12px] leading-[1.35] break-words text-status-warn-text">
            Paused: main is red
          </span>
        )}
        {isDecisionHold(card) && (
          <span data-testid={`decision-hold-${card.number}`} className="text-[12px] leading-[1.35] break-words text-status-warn-text">
            {card.merge_detail}
          </span>
        )}
        {card.merge_step != null && card.merge_state !== 'base_red' && (
          <MergeStep card={card} turnSeconds={ctx.turnSeconds} prodVerify={!!ctx.prodVerify} ciMerge={!!ctx.ciMerge} headStarted={ctx.mergeHeadStartedAt} />
        )}
        {card.merge_step == null && card.merge_state === 'train' && card.merge_detail && (
          <span data-testid={`merge-line-${card.number}`} className="line-clamp-2 text-[12px] leading-[1.35] break-words text-muted-foreground">
            {isStackedDetail(card.merge_detail) ? `Queued · ${card.merge_detail}` : card.merge_detail}
          </span>
        )}
        {card.merge_step == null && card.merge_state === 'merging' && card.merge_detail && !card.merge_detail.includes('Paused: main is red') && (
          <span data-testid={`merge-wait-${card.number}`} className="text-[12px] leading-[1.35] break-words text-muted-foreground">
            {card.merge_detail}
          </span>
        )}
        {card.test_time_note && (
          <Hint focusable={false} text={"This PR adds more test time than the repo's budget. A warning only: the merge is not blocked."}><span data-testid={`test-time-${card.number}`} className="text-[12px] leading-[1.35] break-words text-status-warn-text">
            {card.test_time_note}
          </span></Hint>
        )}
        {mergeFailed && (card.merge_summary ?? card.merge_detail) && (
          <span
            data-testid={`merge-detail-${card.number}`}
            className="line-clamp-2 text-[12px] leading-[1.35] break-words text-status-fail-text"
          >
            {card.merge_summary ?? card.merge_detail}
          </span>
        )}
        {card.merge_group === 'blocked' && card.merge_gate && !mergeFailed && card.merge_state !== 'pending' && (
          <span data-testid={`merge-gate-${card.number}`} className="text-[12px] leading-[1.35] break-words text-status-warn-text">
            {card.merge_gate}
          </span>
        )}
        {card.merge_group === 'blocked' && card.merge_state === 'conflict' && card.merge_detail && !mergeFailed && (
          <span data-testid={`merge-conflict-detail-${card.number}`} className="line-clamp-2 text-[12px] leading-[1.35] break-words text-muted-foreground">
            {card.merge_detail}
          </span>
        )}
        {card.merge_state === 'needs_review' && !card.merge_reviewed && card.merge_detail && (
          <span data-testid={`merge-review-reason-${card.number}`} className="line-clamp-2 text-[12px] leading-[1.35] break-words text-muted-foreground">
            {card.merge_detail}
          </span>
        )}
        {card.merge_state === 'pending' && card.merge_detail && (
          <span data-testid={`merge-wait-${card.number}`} className="text-[12px] leading-[1.35] break-words text-status-warn">
            {card.merge_detail}
          </span>
        )}
        <Labels labels={card.labels} />

        {run && running && (
          <span className="flex items-center gap-2 text-xs text-muted-foreground">
            <StatusDot status="running" />
            <span className="min-w-0 flex-1 truncate text-foreground/80">{run.current.length ? run.current.join(' · ') : 'Starting…'}</span>
            <Elapsed startedAt={run.started_at} waitedMs={run.waited_ms ?? 0} />
            <span className="tabular-nums">{formatCost(run.cost_usd)}</span>
          </span>
        )}
        {run && running && <CardProgress run={run} />}
        {run && running && run.research && (
          <span
            data-testid={`research-${card.number}`}
            className="inline-flex w-fit items-center gap-1 rounded-full bg-node-research/12 px-1.5 py-px text-[11px] font-medium text-node-research ring-1 ring-node-research/25 ring-inset"
          >
            <FlaskConicalIcon className="size-3" aria-hidden /> Research {run.research[0]}/{run.research[1]}
          </span>
        )}
        {run && review && (
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground" data-testid={`review-${card.number}`}>
            <Hint focusable={false} text={review.node_name}><span
              data-kind={review.kind}
              className="inline-flex items-center gap-1 rounded-full bg-brand/10 px-1.5 py-px text-[11px] font-medium text-brand ring-1 ring-brand/25 ring-inset"
            >
              <HandIcon className="size-3" aria-hidden /> {reviewBadgeText(review.kind, review.questions)}
            </span></Hint>
            {review.answered ? (
              <span className="inline-flex items-center gap-1.5 text-foreground/80"><StatusDot status="queued" /> Resuming…</span>
            ) : (
              <Waiting since={review.since} />
            )}
          </span>
        )}
        {run && review?.kind === 'not_done' && review.reasons?.[0] && !review.answered && (
          <Hint focusable={false} text={review.reasons.length > 1 ? <ul className="list-disc space-y-1 pl-4">{review.reasons.map((r, i) => <li key={i} className="break-words">{r}</li>)}</ul> : review.reasons[0]}>
            <p className="line-clamp-2 text-xs break-words text-muted-foreground" data-testid={`review-reason-${card.number}`}>
              {review.nothing_fixed ? 'It looks like nothing was fixed: ' : 'Some of the ask may be missing: '}{review.reasons[0]}{review.reasons.length > 1 ? ` (+${review.reasons.length - 1} more)` : ''}
            </p>
          </Hint>
        )}
        {run && review?.kind === 'questions' && review.net_first && !review.answered && (
          <Hint focusable={false} text={review.net_first}><p className="line-clamp-2 text-xs break-words text-muted-foreground" data-testid={`net-first-${card.number}`}>Net first: {review.net_first}</p></Hint>
        )}
        {run && run.status === 'queued' && !review?.answered && (
          card.blocked_waiting ? (
            <span data-testid={`waiting-blockers-${card.number}`} className="flex items-center gap-2 text-xs text-muted-foreground">
              <HourglassIcon className="size-3.5 text-status-warn-text" aria-hidden /> Waiting on blockers
            </span>
          ) : (
            <span className="flex items-center gap-2 text-xs text-muted-foreground">
              <StatusDot status="queued" /> Queued
            </span>
          )
        )}
        {card.umbrella && (
          <Hint focusable={false} text={card.tracking ? UMBRELLA_TRACKING_TITLE : UMBRELLA_TITLE}><span
            data-testid={`umbrella-${card.number}`}
            className="inline-flex w-fit max-w-full items-center truncate gap-1 rounded-full bg-brand/10 px-1.5 py-px text-[11px] font-medium text-brand ring-1 ring-brand/20 ring-inset"
          >
            <LayersIcon className="size-3" aria-hidden />
            {card.tracking ? umbrellaCount(card) : 'Umbrella'}
          </span></Hint>
        )}
        {card.dependency_loop && (
          <Hint focusable={false} text={"These issues block each other, so neither will start. Remove one 'blocked by' on GitHub."}><span
            data-testid={`dependency-loop-${card.number}`}
            className="inline-flex w-fit items-center gap-1 rounded-full bg-status-fail/8 px-1.5 py-px text-[11px] font-medium text-status-fail-text ring-1 ring-status-fail/25 ring-inset"
          >
            <RepeatIcon className="size-3" aria-hidden /> dependency loop
          </span></Hint>
        )}
        {column?.kind === 'group' && run && <Branches branches={run.branches} />}

        {isFailed && run && !card.verify && (
          <Hint focusable={false} text={run.error?.message}><span className="flex items-start gap-1.5 rounded-md bg-status-fail/8 px-2 py-1.5 text-xs text-status-fail-text">
            <TriangleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden />
            <span className="min-w-0 break-words">{failReason(run.error?.reason ?? (run.status === 'cancelled' ? 'cancelled' : null))}</span>
          </span></Hint>
        )}
        {(isDone || column?.kind === 'verified') && run && (
          <span className="flex items-center gap-2 text-xs text-muted-foreground">
            {column?.title === 'Done' && (
              <>
                <span className="text-status-ok-text">Done</span>
                <span aria-hidden>·</span>
              </>
            )}
            <span className="tabular-nums">{formatDuration(run.duration_ms)}</span>
            <span aria-hidden>·</span>
            <span className="tabular-nums">{formatCost(run.cost_usd)}</span>
          </span>
        )}

        <AuthorNote writtenBy={card.written_by} className="text-[11px]" />
        {card.awaiting_ok && <p data-testid="awaiting-ok" className="text-[11px] font-medium text-status-warn-text">Waiting for your OK: use “{column?.kind === 'backlog' ? 'Send to Ready' : 'Read and start'}” in the menu</p>}
        <span className="flex items-center gap-2 text-[11px] text-muted-foreground">
          <Avatar login={card.author} />
          <span className="min-w-0 flex-1 truncate">{card.author ?? 'unknown'}</span>
          <Hint focusable={false} text={new Date(card.updated_at).toLocaleString()}><time dateTime={card.updated_at}>{formatRelative(card.updated_at)}</time></Hint>
        </span>
      </button>

      {!overlay && ctx.managerNotes?.get(card.number) && (
        <ManagerNote ticket={card.number} note={ctx.managerNotes.get(card.number)!} onUndo={ctx.managerUndo} undoing={ctx.managerUndoing ?? null} />
      )}
      {!overlay && card.carried_from != null && card.run?.pr && <CarriedNote ticket={card.number} from={card.carried_from} />}
      {!overlay && ctx.nets?.get(card.number) && <NetCardBody net={ctx.nets.get(card.number)!} />}
      {card.verify && <CardVerifyBlock card={card} workflow={ctx.workflow} />}
      {card.umbrella && (card.sub_tickets?.length ?? 0) > 0 && !overlay && (
        <StackSection
          className="px-3 pb-3"
          subTickets={card.sub_tickets!}
          hold={card.stack_hold}
          waitingForSlot={ctx.waitingForSlot?.[String(card.number)] ?? 0}
          onOpen={(n) => ctx.openIssue?.(n)}
        />
      )}
      {run?.stack_on != null ? (
        <StackBadge cardNumber={card.number} on={run.stack_on} url={card.url.replace(/\/\d+$/, `/${run.stack_on}`)} />
      ) : (
        (card.blocked_by?.length ?? 0) > 0 && <BlockedBy card={card} repo={ctx.repo} />
      )}
      {!overlay && run?.stack_hold?.kind === 'inspector' && <InspectorHold hold={run.stack_hold} ticket={card.number} />}
      {!overlay && run?.stack_hold?.kind === 'lane' && <LaneHold hold={run.stack_hold} ticket={card.number} />}
      {!overlay && card.lane && <LaneLine card={card} />}
      {!overlay && card.autonomous && <AutonomousLine card={card} />}
      {!overlay && card.umbrella && card.final_pr && (
        <FinalPrRow pr={card.final_pr} repo={ctx.repo} number={card.number} yourTurn={card.autonomous?.your_turn === true} />
      )}
      {!overlay && card.umbrella_mode === 'integrated' && (
        <UmbrellaModeBadge cardNumber={card.number} branch={card.umbrella_branch} phase={card.umbrella ? card.umbrella_phase : null}
          link={card.umbrella && card.run && ctx.repo ? repoPath(ctx.repo, `/runs/${card.number}/${card.run.seq}`) : null} />
      )}
      {!overlay && card.inspector_suggestion && <InspectorSuggestionBadge cardNumber={card.number} suggestion={card.inspector_suggestion} />}

      {!overlay && <Overlaps card={card} />}

      {(card.model_override || card.effort_override) && (
        <div className="px-3 pb-2"><CardModelChip model={card.model_override} effort={card.effort_override} /></div>
      )}

      {!overlay && <CardMenu card={card} column={column} className="absolute top-1.5 right-1.5" />}

      {!overlay && (isDone && run?.pr || isFailed || (isReview && review && !review.answered) || (ctx.merge && canSendBackFromMerge(card))) && (
        <div className="flex flex-wrap items-center gap-2 px-3 pb-3 max-md:pb-3.5">
          {isDone && run?.pr && (
            <a
              href={run.pr.url}
              target="_blank"
              rel="noreferrer noopener"
              data-testid={`pr-link-${card.number}`}
              className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'max-md:h-11')}
            >
              <GitPullRequestIcon /> PR #{run.pr.number} <ExternalLinkIcon className="size-3 text-muted-foreground" />
            </a>
          )}
          {isDone && run?.pr && ctx.merge && canMarkReviewed(card) && (
            <Button variant="outline" size="sm" className="max-md:h-11" data-testid={`mark-reviewed-${card.number}`} onClick={() => ctx.actions.setReviewed(card.number, true)}>
              <CircleCheckBigIcon /> Mark reviewed
            </Button>
          )}
          {ctx.merge && run?.pr && card.merge_state === 'draft' && (
            <Button
              variant="outline" size="sm" className="max-md:h-11" data-testid={`mark-ready-${card.number}`}
              disabled={markingReady} onClick={() => { setPendingReady(true); void ctx.actions.markReady(card.number).finally(() => setPendingReady(false)) }}
            >
              {markingReady ? <Loader2Icon className="animate-spin" /> : <GitPullRequestIcon />} Mark PR ready for review
            </Button>
          )}
          {isReview && review && !review.answered && review.kind === 'studio' && repo && (
            <Link
              to={repoPath(repo, `/design/${card.number}`)} data-testid={`studio-${card.number}`}
              className={cn(buttonVariants({ size: 'sm' }), 'max-md:h-11 max-md:flex-1')}
            >
              <PaletteIcon /> Open studio
            </Link>
          )}
          {isReview && review && !review.answered && review.kind === 'net' && repo && (
            <Link
              to={repoPath(repo, `/net/${card.number}`)} data-testid={`net-${card.number}`}
              className={cn(buttonVariants({ size: 'sm' }), 'max-md:h-11 max-md:flex-1')}
            >
              <ShieldCheckIcon /> Open safety net
            </Link>
          )}
          {isReview && review && !review.answered && !((review.kind === 'studio' || review.kind === 'net') && repo) && (
            <Button size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`answer-${card.number}`} onClick={() => ctx.openReview(card.number)}>
              {review.kind === 'environment' ? <><RotateCcwIcon /> Retry check…</> : <><MessageSquareReplyIcon /> Answer</>}
            </Button>
          )}
          {ctx.merge && canRetryMerge(card) && (
            <Button variant="outline" size="sm" className="max-md:h-11" data-testid={`retry-merge-${card.number}`} aria-label={`Retry merge of #${card.number}`} onClick={() => ctx.runAction('retry_merge', card.number)}>
              <GitMergeIcon /> Retry merge
            </Button>
          )}
          {ctx.merge && canSendBackFromMerge(card) && (
            <>
              <Button
                variant="outline" size="sm" className="max-md:h-11" data-testid={`send-back-${card.number}`}
                aria-label={`Send #${card.number} back to the Coder`} disabled={!!sendBackBlock(card)}
                onClick={() => ctx.runAction('send_back', card.number)}
              >
                <SendIcon /> Send back to Coder
              </Button>
              {sendBackBlock(card) && (
                <p className="w-full text-xs text-muted-foreground" data-testid={`send-back-reason-${card.number}`}>{sendBackBlock(card)}</p>
              )}
            </>
          )}
          {isFailed && (
            <Button variant="outline" size="sm" className="max-md:h-11" data-testid={`retry-${card.number}`} onClick={() => ctx.actions.retry(card.number, 'scratch')}>
              <RotateCcwIcon /> Retry
            </Button>
          )}
        </div>
      )}
    </div>
  )
})
