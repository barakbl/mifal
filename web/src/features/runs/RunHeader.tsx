import { Hint } from '@/components/hint'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  BookOpenIcon, ChevronDownIcon, CircleAlertIcon, ClockIcon, CoinsIcon, ExternalLinkIcon, FolderIcon, GitBranchIcon, GitPullRequestIcon, ImageIcon,
  HourglassIcon, InfoIcon, MessageSquareReplyIcon, PaletteIcon, PlayIcon, RotateCcwIcon, ScanSearchIcon, SendIcon, SquareIcon, StepForwardIcon, TimerIcon,
} from 'lucide-react'
import { Link, useLocation } from 'react-router'
import { toast } from 'sonner'
import { StatusBadge, StatusDot } from '@/components/run-status'
import { AutonomyChip } from '@/features/autonomy/AutonomyChip'
import { ModelChip } from '@/features/modelpicker/ModelChip'
import { NetFrozenChip } from './NetStepInfo'
import { ReviewPanel } from '@/features/review/ReviewPanel'
import { RiskBadge } from '@/features/review/RiskBadge'
import { RISK_STYLE } from '@/features/review/lib'
import { useTypeMap } from '@/features/workflows/hooks'
import { ReplaceDialog } from '@/features/board/ReplaceDialog'
import { replaceFacts } from '@/features/board/replaces'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { ChallengeThis } from '@/features/challenger/ChallengeThis'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { api, qk } from '@/lib/api/client'
import type { ReplaceFacts, RunDetail, RunSummary } from '@/lib/api/types'
import { formatCost, formatDuration, formatRelative, formatTokens, formatTokenSplit, formatTokenSummary, otherTokens, sumTokens, totalTokens, runWaitedMs, runWorkMs, useNow } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { copyText, CopyButton, Tip } from './common'
import { PublishShotsDialog } from './PublishShotsDialog'
import { RerunReviewsDialog } from './RerunReviewsDialog'
import { SendBackDialog } from './SendBackDialog'
import { sendBackBlock } from '@/features/board/lib'
import { InspectorPanel } from './InspectorPanel'
import { RunVerify } from './RunVerify'
import { canRetryMerge, canSendBackFromMerge, useRetryMerge } from '@/features/board/merge'
import { useOneMoreRound, useRunBoard } from './hooks'
import { RunStory } from './RunStory'
import { describeError, estimateRerunCost, mergeHeaderState, outcomeLine, type MergeTone } from './lib/model'

/** The merge tone as the run status whose badge colours it. */
const MERGE_BADGE: Record<MergeTone, 'succeeded' | 'failed' | 'interrupted' | 'running' | 'pending'> = {
  ok: 'succeeded', fail: 'failed', warn: 'interrupted', info: 'running', muted: 'pending',
}

const KIND_LABEL = { issue: null, feedback: 'PR feedback', explore: 'Explore', review: 'Review rerun', verify: 'Prod verify', umbrella: 'Umbrella inspector' } as const

function Stat({ icon: Icon, children, label }: { icon: typeof ClockIcon; children: React.ReactNode; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground" aria-label={label}>
      <Icon className="size-3.5" aria-hidden />
      <span className="font-mono text-foreground/90 tabular-nums">{children}</span>
    </span>
  )
}

export function RunPicker({ runs, current, onSelect }: { runs: RunSummary[]; current: number; onSelect: (seq: number) => void }) {
  const sorted = [...runs].sort((a, b) => b.seq - a.seq)
  const total = sorted.length
  if (total <= 1) return <span className="text-sm text-muted-foreground">Run {current}</span>
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        data-testid="run-picker"
        render={<Button variant="outline" size="sm" aria-label={`Run ${current} of ${total}, switch run`} />}
      >
        Run {current} of {total}
        <ChevronDownIcon />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-72 min-w-72">
        {sorted.map((r) => (
          <DropdownMenuItem key={r.seq} onClick={() => onSelect(r.seq)} aria-current={r.seq === current ? 'true' : undefined} className={cn('gap-2', r.seq === current && 'bg-muted')}>
            <StatusDot status={r.status} />
            <span className="font-medium">Run {r.seq}</span>
            {r.kind === 'feedback' && <span className="text-xs text-muted-foreground">feedback</span>}
            {r.kind === 'review' && <span className="text-xs text-muted-foreground">review rerun</span>}
            <span className="ml-auto text-xs text-muted-foreground">{formatRelative(r.created_at)} · {formatCost(r.cost_usd)}</span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** "N learnings proposed" (links to the Knowledge page) and a quiet retro status. */
function RetroLine({ retro, repo, ticket, seq }: { retro: NonNullable<RunDetail['record']['retro']>; repo: string; ticket: string; seq: number }) {
  const qc = useQueryClient()
  const again = useMutation({
    mutationFn: () => api.retryRetro(repo, ticket, seq),
    onSuccess: () => toast.success('Retro started'),
    onError: (e) => toast.error('Could not retry', { description: e instanceof Error ? e.message : String(e) }),
    onSettled: () => void qc.invalidateQueries({ queryKey: qk.run(repo, ticket, seq) }),
  })
  const n = retro.items.length
  if (n === 0 && retro.status !== 'running' && retro.status !== 'failed') return null
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm" data-testid="run-retro" data-status={retro.status}>
      {n > 0 && (
        <Link to={repoPath(repo, '/knowledge')} data-testid="run-learnings" className="inline-flex items-center gap-1.5 rounded font-medium text-primary outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/50">
          <BookOpenIcon className="size-3.5" aria-hidden />{n} {n === 1 ? 'learning' : 'learnings'} proposed
        </Link>
      )}
      {retro.status === 'running' && <span className="text-xs text-muted-foreground" data-testid="retro-status">Reviewing what this run learned…</span>}
      {retro.status === 'failed' && (
        <>
          <span className="min-w-0 text-xs break-words text-muted-foreground" data-testid="retro-status">No learnings: the retro failed{retro.error ? ` (${retro.error})` : ''}</span>
          <Button type="button" size="xs" variant="outline" disabled={again.isPending} onClick={() => again.mutate()} data-testid="retro-retry">Retry</Button>
        </>
      )}
    </div>
  )
}

export function RunHeader({
  detail, runs, onSelectSeq, onGotoStep,
}: { detail: RunDetail; runs: RunSummary[]; onSelectSeq: (seq: number) => void; onGotoStep: (id: string) => void }) {
  const r = detail.record
  const qc = useQueryClient()
  const repo = useRepoId()
  const live = r.status === 'running'
  const now = useNow(live || r.status === 'waiting')
  const [confirmCancel, setConfirmCancel] = useState(false)
  const { hash } = useLocation()
  const [answering, setAnswering] = useState(() => hash === '#answer') // the inbox's Answer link
  const [confirmRerun, setConfirmRerun] = useState(false)
  const [sendingBack, setSendingBack] = useState(false)
  const [replace, setReplace] = useState<ReplaceFacts | null>(null)
  const isIssue = r.kind !== 'explore' && /^\d+$/.test(r.ticket)
  const issueNo = isIssue ? Number(r.ticket) : null
  const [publishingShots, setPublishingShots] = useState(false)
  const shots = useQuery({
    queryKey: qk.ticketShots(repo, issueNo ?? 0), queryFn: () => api.getShots(repo, issueNo!), enabled: issueNo != null, retry: false, staleTime: 30_000,
  })

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: qk.run(repo, r.ticket, r.seq) })
    void qc.invalidateQueries({ queryKey: qk.runs(repo, r.ticket) })
    void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] }) // the boards
  }
  const cancel = useMutation({
    mutationFn: () => api.cancelIssue(repo, issueNo!),
    onSuccess: () => { toast.success('Cancelling the run…'); refresh() },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not cancel the run'),
  })
  const retry = useMutation({
    mutationFn: ({ mode, confirm }: { mode: 'scratch' | 'resume'; confirm?: boolean }) =>
      api.retryIssue(repo, issueNo!, confirm ? { mode, confirm_replace: true } : { mode }),
    onSuccess: (run) => { toast.success(`Run ${run.seq} queued`); refresh(); onSelectSeq(run.seq) },
    onError: (e) => {
      const facts = replaceFacts(e)
      if (facts !== null) setReplace(facts) // a reset of a branch with an open PR: confirm first
      else toast.error(e instanceof Error ? e.message : 'Could not retry the run')
    },
  })

  const rerun = useMutation({
    mutationFn: () => api.rerunReviews(repo, issueNo!),
    onSuccess: (run) => { toast.success(`Rerunning the reviews (run ${run.seq})`); refresh(); onSelectSeq(run.seq) },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not rerun the reviews'),
  })
  const canRerun = isIssue && !!r.pr && (r.status === 'succeeded' || r.status === 'waiting')

  const latestSeq = runs.reduce((m, x) => Math.max(m, x.seq), 0)
  const notLatest = runs.length > 0 && r.seq < latestSeq
  const canSendBackRun = isIssue && !!r.pr && r.status === 'succeeded'
  // a failed run that used up its review rounds: one more round (Send back on the PR of this or an earlier run) instead of Resume
  const exhausted = isIssue && r.status === 'failed' && r.error?.reason === 'retries_exhausted'
  const oneMore = useOneMoreRound(issueNo, exhausted && !notLatest)
  const canOneMore = exhausted && !notLatest && !!oneMore.data?.available
  const wf = r.workflow_id
  const wfList = useQuery({ queryKey: qk.workflows(repo), queryFn: () => api.listWorkflows(repo), enabled: !!wf, staleTime: 10_000 })
  const typeMap = useTypeMap()
  const wfMeta = wfList.data?.find((w) => w.meta.id === wf)?.meta
  const board = useRunBoard(r.workflow_id, r.kind)
  const merge = mergeHeaderState(r, detail.merge_stages, board.data)
  const retryMerge = useRetryMerge(wf ?? '')
  const [retryingMerge, setRetryingMerge] = useState(false)
  // the board decides the merge badge: until it loads, a succeeded run with a PR shows a skeleton, not a status that then flips
  const boardPending = canSendBackRun && !!wf && board.isLoading
  const canRetry = !!merge?.card && canRetryMerge(merge.card)
  let position: number | null = null
  if (r.status === 'queued' && board.data && issueNo != null) {
    const mine = board.data.cards.find((c) => c.number === issueNo)
    if (mine?.queue_pos != null) {
      const qp = mine.queue_pos
      position = 1 + board.data.cards.filter((c) => c.run?.status === 'queued' && c.queue_pos != null && c.queue_pos < qp).length
    }
  }

  const sendBackCard = canSendBackRun && issueNo != null ? board.data?.cards?.find((c) => c.number === issueNo) : undefined
  const sendBackBlocked = !canSendBackRun ? null : sendBackCard ? sendBackBlock(sendBackCard) : sendBackBlock({ state: 'open', merge_state: null, run: r })
  // a merged or closed PR: nothing to send back, so no button and no notice (an old run would carry it for ever)
  const canSendBack = canSendBackRun && sendBackBlocked !== 'The PR is merged or closed'
  const sendBackReason = !canSendBack ? null : notLatest ? `Run ${latestSeq} is the latest run of this ticket; send that one back` : sendBackBlocked
  // after a failed merge the dialog opens with what failed, as the board card does
  const sendBackFailure = sendBackCard && canSendBackFromMerge(sendBackCard) ? sendBackCard.merge_detail : null
  const title = r.kind === 'explore' ? 'Explore repository' : (r.issue?.title ?? `Ticket ${r.ticket}`)
  const running = r.steps.filter((s) => s.status === 'running')
  const elapsed = live || r.status === 'waiting' ? runWorkMs(r, now) : (r.duration_ms ?? runWorkMs(r))
  const waited = runWaitedMs(r, now)
  const t = r.tokens
  const runTotal = totalTokens(t)
  const stepTokens = r.steps.map((s) => s.tokens)
  const stepsTotal = totalTokens(sumTokens(stepTokens))
  const otherTotal = totalTokens(otherTokens(t, stepTokens))
  const subscription = r.billing === 'subscription'
  const kind = KIND_LABEL[r.kind]
  const err = r.error ? describeError(r.error) : null
  const terminal = r.status === 'failed' || r.status === 'cancelled'
  const story = detail.story ?? []
  const outcome = outcomeLine(r, story.length > 0)
  const inStudio = r.steps.some((s) => s.node_type === 'studio' && s.status === 'waiting')
  const waitingStep = r.status === 'waiting' ? (r.waiting_step ?? r.steps.find((s) => s.status === 'waiting')?.id ?? null) : null

  return (
    <header className="space-y-3" data-testid="run-header">
      <div className="space-y-1.5">
        <h1 className="text-lg leading-snug font-semibold tracking-tight break-words sm:text-xl">
          {isIssue && (
            r.issue?.url
              ? <a href={r.issue.url} target="_blank" rel="noreferrer" className="mr-2 font-mono text-base font-medium text-muted-foreground hover:text-foreground hover:underline touch-target-inline">#{r.ticket}</a>
              : <span className="mr-2 font-mono text-base font-medium text-muted-foreground">#{r.ticket}</span>
          )}
          {title}
        </h1>
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-2">
          {boardPending
            ? <Skeleton data-testid="run-status-skeleton" className="h-6 w-36 rounded-full" aria-label="Loading the merge state" />
            : merge
            ? <span data-testid="run-merge-status" data-merge={merge.kind} className="inline-flex max-w-full min-w-0 break-words [&>*]:max-w-full [&>*]:whitespace-normal"><StatusBadge status={MERGE_BADGE[merge.tone]} label={merge.label} /></span>
            : <StatusBadge status={r.status} />}
          {kind && <Badge variant="outline" className="h-6">{kind}</Badge>}
          {wf && (
            <span data-testid="run-workflow" className="inline-flex min-w-0 items-center gap-1.5 text-sm text-muted-foreground">
              <WorkflowTypeIcon type={wfMeta ? typeMap.get(wfMeta.type) : undefined} />
              <span className="truncate font-medium text-foreground/80">{wfMeta?.name ?? wf}</span>
              {r.workflow_version != null && <span className="tabular-nums">· v{r.workflow_version}</span>}
            </span>
          )}
          {live && running.length > 0 && (
            <span data-testid="current-steps" className="inline-flex min-w-0 items-center gap-1.5 text-sm text-muted-foreground">
              <PlayIcon className="size-3.5 shrink-0 text-status-active-text" aria-hidden />
              <span className="truncate">{running.map((s) => s.node_name).join(', ')}</span>
            </span>
          )}
          {r.status === 'waiting' && (
            <span data-testid="waiting-note" className="inline-flex items-center gap-1.5 text-sm font-medium text-brand">
              {r.kind === 'verify' ? 'Waiting for your approval' : r.kind === 'umbrella' ? 'Parked: wakes on a sibling event' : 'Waiting for your answer'}
            </span>
          )}
          {r.status === 'queued' && (
            <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground">
              <ClockIcon className="size-3.5" aria-hidden />
              {position != null ? `Waiting for a free slot · position ${position}` : 'Queued'}
            </span>
          )}
          <RunPicker runs={runs} current={r.seq} onSelect={onSelectSeq} />
        </div>
      </div>

      {issueNo != null && <div className="flex flex-wrap items-center gap-2"><AutonomyChip number={issueNo} /><ModelChip number={issueNo} tip={r.coder_tip ?? null} />{r.net_frozen && <NetFrozenChip />}</div>}

      {r.risk && (
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1" data-testid="run-risk">
          <span className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">Risk</span>
          <RiskBadge risk={r.risk} effective={r.risk_effective} testId="run-risk-badge" className="h-6 px-2 text-xs" />
          {r.risk_effective ? (
            <>
              <span data-testid="run-risk-reason" className={cn('min-w-0 text-sm break-words', RISK_STYLE[r.risk_effective.level].text)}>{r.risk_effective.reason}</span>
              {r.risk_effective.mode === 'observe' && (
                <span data-testid="run-risk-observe" className="min-w-0 text-xs text-muted-foreground">Observe: the merge rules still use the Planner’s level.</span>
              )}
            </>
          ) : r.risk.note && <span className={cn('min-w-0 text-sm break-words', RISK_STYLE[r.risk.level].text)}>{r.risk.note}</span>}
        </div>
      )}

      <RunVerify record={r} />
      <InspectorPanel record={r} autonomous={detail.autonomous_seq != null} />

      {merge?.kind === 'failed' && merge.summary && (
        <p data-testid="run-merge-summary" className="text-sm font-medium break-words text-status-fail-text">{merge.summary}</p>
      )}

      {(r.warnings ?? []).map((w) => (
        <p key={w} role="status" data-testid="run-warning" className="rounded-lg bg-status-warn/10 px-3 py-2 text-sm break-words text-status-warn-text">{w}</p>
      ))}

      <RunStory story={story} lead={outcome} onGotoStep={onGotoStep} />

      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5">
        <Stat icon={TimerIcon} label="Elapsed">{formatDuration(elapsed)}</Stat>
        {waited >= 1000 && (
          <Stat icon={HourglassIcon} label="Waited for you">
            <span data-testid="run-waited">{formatDuration(waited)}</span>
          </Stat>
        )}
        {subscription ? (
          <Stat icon={CoinsIcon} label="Billing">
            <Badge variant="secondary" data-testid="run-billing">Subscription</Badge>
          </Stat>
        ) : (
          <Stat icon={CoinsIcon} label="Cost">{formatCost(r.cost_usd)}</Stat>
        )}
        <Tip label={
          <span className="grid grid-cols-[auto_auto] gap-x-3 font-mono" data-testid="run-tokens-tip">
            <span>fresh input</span><span className="text-right">{t.input.toLocaleString()}</span>
            <span>cache read</span><span className="text-right">{t.cache_read.toLocaleString()}</span>
            <span>cache write</span><span className="text-right">{t.cache_write.toLocaleString()}</span>
            <span>output</span><span className="text-right">{t.output.toLocaleString()}</span>
            <span>total</span><span className="text-right">{runTotal.toLocaleString()}</span>
            {otherTotal > 0 && (
              <>
                <span>Steps</span><span className="text-right" data-testid="run-tokens-steps">{stepsTotal.toLocaleString()}</span>
                <span>Merge and other calls</span><span className="text-right" data-testid="run-tokens-other">{otherTotal.toLocaleString()}</span>
              </>
            )}
          </span>
        }>
          <span tabIndex={0} data-testid="run-tokens" className="inline-flex cursor-default items-center gap-1.5 rounded text-sm text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/50" aria-label={formatTokenSummary(t)}>
            <span className="font-mono text-foreground/90 tabular-nums">{formatTokens(runTotal)}</span> tokens
          </span>
        </Tip>
        {subscription && (
          <Tip label={<span data-testid="run-billing-tip">Would have cost {formatCost(r.cost_usd)} on the API usage plan</span>}>
            <span
              tabIndex={0} role="img" data-testid="run-billing-info" aria-label={`API price: ${formatCost(r.cost_usd)}`}
              className="inline-flex cursor-default items-center rounded text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
            >
              <InfoIcon className="size-3.5" aria-hidden />
            </span>
          </Tip>
        )}
        <span data-testid="run-tokens-compact" className="w-full text-xs break-words text-muted-foreground md:hidden">{formatTokenSplit(t)}</span>
        {r.branch && (
          <span className="inline-flex min-w-0 items-center gap-1 text-sm text-muted-foreground">
            <GitBranchIcon className="size-3.5 shrink-0" aria-hidden />
            <Hint text={r.branch}><code className="truncate font-mono text-xs text-foreground/90">{r.branch}</code></Hint>
            <CopyButton text={r.branch} label="Copy branch name" />
          </span>
        )}
      </div>

      {r.retro && <RetroLine retro={r.retro} repo={repo} ticket={r.ticket} seq={r.seq} />}

      <div className="flex flex-wrap items-center gap-2">
        {r.status === 'succeeded' && r.pr && (
          <a href={r.pr.url} target="_blank" rel="noreferrer" data-testid="open-pr" className={buttonVariants({ size: 'sm' })}>
            <GitPullRequestIcon />Open PR #{r.pr.number}<ExternalLinkIcon />
          </a>
        )}
        {r.finished_at != null && (
          <ChallengeThis repo={repo} className="max-md:h-11" target={{ subject: `Run ${r.ticket}/${r.seq}`, run: `${r.ticket}/${r.seq}`, title: 'Challenge this run', suggestion: `Why did run ${r.ticket}/${r.seq} cost what it did?` }} />
        )}
        {r.issue?.url && (
          <a href={r.issue.url} target="_blank" rel="noreferrer" className={buttonVariants({ variant: 'outline', size: 'sm' })}>
            Issue on GitHub<ExternalLinkIcon />
          </a>
        )}
        {r.pr && r.status !== 'succeeded' && (
          <a href={r.pr.url} target="_blank" rel="noreferrer" className={buttonVariants({ variant: 'outline', size: 'sm' })}>
            <GitPullRequestIcon />PR #{r.pr.number}<ExternalLinkIcon />
          </a>
        )}
        <Button variant="outline" size="sm" onClick={() => void copyText(detail.run_dir, 'Run folder path copied')}>
          <FolderIcon />Copy run folder path
        </Button>
        {issueNo != null && shots.data?.available && (
          <Button variant="outline" size="sm" className="max-md:min-h-11" data-testid="run-publish-shots" onClick={() => setPublishingShots(true)}>
            <ImageIcon />Publish shots
          </Button>
        )}
        <span className="mx-1 hidden h-5 w-px bg-border sm:block" aria-hidden />
        {waitingStep && isIssue && inStudio && (
          <Link to={repoPath(repo, `/design/${issueNo}`)} data-testid="run-studio" className={buttonVariants({ size: 'sm' })}>
            <PaletteIcon />Open studio
          </Link>
        )}
        {waitingStep && isIssue && !inStudio && (
          <Button size="sm" id="answer" data-testid="run-answer" onClick={() => setAnswering(true)}>
            <MessageSquareReplyIcon />Answer
          </Button>
        )}
        {(r.status === 'running' || r.status === 'queued' || r.status === 'waiting') && isIssue && (
          <Button variant="destructive" size="sm" onClick={() => setConfirmCancel(true)} disabled={cancel.isPending}>
            <SquareIcon />Cancel
          </Button>
        )}
        {canRerun && (
          <Button size="sm" variant="outline" data-testid="run-rerun-reviews" onClick={() => setConfirmRerun(true)} disabled={rerun.isPending}>
            <ScanSearchIcon />Rerun reviews
          </Button>
        )}
        {canSendBack && (
          <Button
            size="sm" variant="outline" data-testid="run-send-back" className="max-md:h-11" disabled={!!sendBackReason}
            aria-describedby={sendBackReason ? 'run-send-back-reason' : undefined}
            onClick={() => setSendingBack(true)}
          >
            <SendIcon />Send back to Coder
          </Button>
        )}
        {canRetry && merge?.card && (
          <Button size="sm" variant="outline" data-testid="run-retry-merge" className="max-md:h-11" disabled={retryingMerge} onClick={() => {
            if (retryingMerge) return
            setRetryingMerge(true)
            void retryMerge(merge.card!.number).finally(() => setRetryingMerge(false))
          }}>
            <RotateCcwIcon />Retry merge
          </Button>
        )}
        {canOneMore && (
          <Button size="sm" variant="outline" data-testid="run-one-more-round" className="max-md:h-11" onClick={() => setSendingBack(true)}>
            <SendIcon />One more round
          </Button>
        )}
        {terminal && isIssue && (
          <>
            <Button size="sm" variant="outline" onClick={() => retry.mutate({ mode: 'scratch' })} disabled={retry.isPending}>
              <RotateCcwIcon />Retry from scratch
            </Button>
            {!exhausted && (
              <Button size="sm" variant="outline" onClick={() => retry.mutate({ mode: 'resume' })} disabled={retry.isPending}>
                <StepForwardIcon />Resume from failed step
              </Button>
            )}
          </>
        )}
      </div>

      {err && (r.status === 'failed' || r.status === 'cancelled') && (
        <div role="alert" data-testid="error-banner" className="flex gap-3 rounded-lg border border-status-fail/35 bg-status-fail/8 px-3 py-2.5">
          <CircleAlertIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-hidden />
          <div className="min-w-0 flex-1 space-y-0.5 text-sm">
            <p className="font-semibold text-status-fail-text">{err.title}</p>
            {err.message && <p className="break-words text-foreground/90">{err.message}</p>}
            {err.step && (
              <button type="button" onClick={() => onGotoStep(err.step!)} className="text-xs font-medium text-status-fail-text underline underline-offset-2 outline-none focus-visible:ring-2 focus-visible:ring-ring/50">
                Failing step: {err.step}
              </button>
            )}
          </div>
        </div>
      )}

      {waitingStep && issueNo != null && (
        <ReviewPanel
          open={answering}
          onOpenChange={setAnswering}
          number={issueNo}
          ticket={r.ticket}
          seq={r.seq}
          stepId={waitingStep}
          title={r.issue?.title}
        />
      )}

      {sendBackReason && (
        <p id="run-send-back-reason" data-testid="run-send-back-reason" className="text-xs text-muted-foreground">
          Send back to Coder is not available: {sendBackReason}.
        </p>
      )}
      <SendBackDialog
        number={sendingBack && issueNo != null ? issueNo : null}
        pr={r.pr?.number ?? null}
        failure={sendBackFailure}
        initialNote={canOneMore ? oneMore.data?.note : null}
        onClose={() => setSendingBack(false)}
        onSent={(run) => { refresh(); onSelectSeq(run.seq) }}
      />

      {issueNo != null && shots.data?.available && <PublishShotsDialog number={issueNo} open={publishingShots} onOpenChange={setPublishingShots} />}
      {canRerun && (
        <RerunReviewsDialog
          open={confirmRerun}
          onOpenChange={setConfirmRerun}
          estimate={estimateRerunCost(r)}
          pending={rerun.isPending}
          onConfirm={() => { setConfirmRerun(false); rerun.mutate() }}
        />
      )}

      <ReplaceDialog
        facts={replace}
        issue={issueNo ?? undefined}
        onCancel={() => setReplace(null)}
        onContinue={() => { setReplace(null); retry.mutate({ mode: 'resume' }) }}
        onStartOver={() => { setReplace(null); retry.mutate({ mode: 'scratch', confirm: true }) }}
      />
      <AlertDialog open={confirmCancel} onOpenChange={setConfirmCancel}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Cancel this run?</AlertDialogTitle>
            <AlertDialogDescription>Running agents are interrupted and the issue moves to Failed. You can retry it afterwards.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep running</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => cancel.mutate()}>Cancel run</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </header>
  )
}
