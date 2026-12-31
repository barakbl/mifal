import { Hint } from '@/components/hint'
import { memo, useMemo } from 'react'
import { ChevronRightIcon, ExternalLinkIcon, GitForkIcon } from 'lucide-react'
import { STEP_META } from '@/features/editor/lib/node-meta'
import { StatusDot, StatusIcon, STATUS_META } from '@/components/run-status'
import { Badge } from '@/components/ui/badge'
import { useStepProgress } from '@/lib/api/stepProgress'
import type { CoderTip, LaneStep, ModelChange, DecisionChange, PrRef, ResearchAgentRecord, RunDetail, StepProgressData, StepRecord, PlannerBoostRecord, TipEffortRecord, TipModelRecord } from '@/lib/api/types'
import { elapsedMs, formatCost, formatTokenSummary, totalTokens, formatDuration, useNow } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { CheckSourceChip, FailureCategoryBadge } from './CheckInfo'
import { RoleChip } from './common'
import { useStepDetail } from './hooks'
import { availableTabs, buildTimeline, lastCoderRun, type AxisTick, type OutcomeChip, type TimelineRow } from './lib/model'
import { BaselineWait } from './BaselineWait'
import { StepProgress } from './StepProgress'
import { SetupRow } from './SetupRow'
import { StepDetailPanel } from './StepDetailPanel'
import { LaneSteps } from './LaneSteps'
import { ShallowBadge, VerdictChip } from './VerdictView'

const TRACK = '@2xl:grid-cols-[minmax(0,1fr)_15rem]'

function barColor(step: StepRecord): string {
  if (step.status === 'failed' || step.outcome === 'fail') return 'bg-status-fail'
  if (step.verdict === 'request_changes') return 'bg-status-warn'
  if (step.status === 'cancelled' || step.status === 'interrupted') return STATUS_META[step.status].solid
  if (step.status === 'running') return 'bg-status-active'
  if (step.status === 'waiting') return 'bg-brand'
  return 'bg-status-ok/80'
}

function Track({ row, axis }: { row: TimelineRow; axis: AxisTick[] }) {
  return (
    <div className="relative h-4 overflow-hidden rounded-sm bg-muted/50" aria-hidden>
      {axis.map((t) => <span key={t.pct} className="absolute inset-y-0 w-px bg-border/60" style={{ left: `${t.pct}%` }} />)}
      <span
        className={cn('absolute inset-y-[3px] rounded-[3px] transition-[width] duration-700 ease-linear motion-reduce:transition-none', barColor(row.step), row.running && 'motion-safe:animate-pulse')}
        style={{ left: `${row.left}%`, width: `${row.width}%`, minWidth: 3 }}
      />
    </div>
  )
}

function ThinBar({ row }: { row: TimelineRow }) {
  return (
    <div className="relative mt-1.5 h-1 overflow-hidden rounded-full bg-muted/70" aria-hidden>
      <span className={cn('absolute inset-y-0 rounded-full', barColor(row.step), row.running && 'motion-safe:animate-pulse')} style={{ left: `${row.left}%`, width: `${row.width}%`, minWidth: 3 }} />
    </div>
  )
}

function Chip({ chip }: { chip: OutcomeChip }) {
  return (
    <span
      data-testid="outcome-chip"
      className={cn(
        'inline-flex h-[22px] max-w-full items-center truncate rounded-full px-2 text-xs font-medium ring-1 ring-inset',
        chip.tone === 'pass' && 'bg-status-ok/12 text-status-ok-text ring-status-ok/25',
        chip.tone === 'fail' && 'bg-status-fail/12 text-status-fail-text ring-status-fail/25',
        chip.tone === 'done' && 'bg-muted text-muted-foreground ring-border',
      )}
    >
      <span className="truncate">{chip.text}</span>
    </span>
  )
}

/** One small chip per research agent: status dot + cost. */
function Swarm({ agents }: { agents: ResearchAgentRecord[] }) {
  return (
    <ul className="flex flex-wrap items-center gap-1 pl-6" aria-label="Research agents" data-testid="swarm-row">
      {agents.map((a) => (
        <li
          key={a.index}
          data-testid={`swarm-${a.index}`}
          data-status={a.status}
          aria-label={`Agent ${a.index}: ${STATUS_META[a.status].label}`}
          className="inline-flex h-[18px] items-center gap-1 rounded-full bg-muted/70 px-1.5 text-[10.5px] text-muted-foreground"
        ><Hint text={`${a.index}. ${a.question}\n${STATUS_META[a.status].label}${a.cost_usd > 0 ? ` · ${formatCost(a.cost_usd)}` : ''}`}>
          <StatusDot status={a.status} className="size-1.5" />
          <span className="font-mono tabular-nums">{a.index}</span>
          {a.cost_usd > 0 && <span className="font-mono tabular-nums">{formatCost(a.cost_usd)}</span>}
        </Hint></li>
      ))}
    </ul>
  )
}

function summaryText(step: StepRecord): string {
  if (step.status === 'interrupted') return 'Resumed after restart'
  if (step.approved_round) return `Approved in round ${step.approved_round} (not re-run)`
  if (step.summary) return step.summary
  if (step.status === 'running') return 'Working…'
  if (step.status === 'waiting') return step.review?.answered_at ? 'Answered, resuming…' : 'Waiting for your answer'
  if (step.error) return step.error.message
  return ''
}

/** The Spec review's "3 of 4 met", read from the step detail (the table is only there; the panel shares the request). */
function SpecMet({ ticket, seq, step }: { ticket: string; seq: number; step: StepRecord }) {
  const q = useStepDetail(ticket, seq, step.id, step.status === 'succeeded' || step.status === 'failed')
  const rows = q.data?.verdict?.spec
  if (!rows || rows.length === 0) return null
  const met = rows.filter((r) => r.verdict === 'met').length
  return <span data-testid="spec-met" className={cn('font-mono text-[11px] tabular-nums', met === rows.length ? 'text-status-ok-text' : 'text-status-warn-text')}>{met} of {rows.length} met</span>
}

interface RowProps {
  row: TimelineRow
  now: number | null
  axis: AxisTick[]
  expanded: boolean
  onToggle: (id: string) => void
  ticket: string
  seq: number
  pr: PrRef | null
  base: string | null
  /** #621: the Coder's departures from the plan's decisions */
  decisionChanges?: DecisionChange[]
  /** #827: the Planner's tip, shown on the Coder step */
  coderTip?: CoderTip | null
  /** the Coder step that ran, for the tip line */
  coderRan?: StepRecord | null
  tipEffort?: TipEffortRecord | null
  tipModel?: TipModelRecord | null
  plannerBoost?: PlannerBoostRecord | null
  /** #832: the owner's model changes of the run; the one whose `first_step` is this step is marked */
  modelChanges?: ModelChange[]
  estimateMs: number | null
  /** #303: the live state of this step from the run detail (the event stream keeps it fresh) */
  progressSeed?: StepProgressData | null
  /** #1583: the steps of the lane, shown under the row of the Coder step that built them */
  laneSteps?: LaneStep[]
}

/** The progress block of a running test check: counts from the event stream, the time bar when there are none. */
export function LiveStepProgress({ ticket, seq, step, now, estimateMs, seed }: { ticket: string; seq: number; step: StepRecord; now: number | null; estimateMs: number | null; seed?: StepProgressData | null }) {
  const progress = useStepProgress(ticket, seq, step.id, seed)
  return <StepProgress label={step.node_name} startedAt={step.started_at} now={now} estimateMs={estimateMs} progress={progress} />
}

const StepRow = memo(function StepRow({ row, now, axis, expanded, onToggle, ticket, seq, pr, base, decisionChanges, coderTip, coderRan, tipEffort, tipModel, plannerBoost, modelChanges, estimateMs, progressSeed, laneSteps }: RowProps) {
  const { step } = row
  const meta = STEP_META[step.node_type]
  const Icon = meta.icon
  const num = String(step.index).padStart(2, '0')
  const dur = step.status === 'running' ? elapsedMs(step.started_at, null, now ?? 0) : step.duration_ms

  const head = (
    <>
      <StatusIcon status={step.status} className="size-4" />
      <span className="font-mono text-xs text-muted-foreground tabular-nums">{num}</span>
      <span className={cn('flex size-5 shrink-0 items-center justify-center rounded-md', meta.tile)}><Icon className="size-3" aria-hidden /></span>
      <span className={cn('min-w-0 truncate text-sm font-medium', step.status === 'skipped' && 'text-muted-foreground')}>{step.node_name}</span>
    </>
  )

  // Start / Join / End: compact, instant
  if (step.node_type === 'start' || step.node_type === 'join' || step.node_type === 'end') {
    const expandable = !!step.error
    const note = step.node_type === 'join' ? row.joinText : null
    return (
      <li id={`step-${step.id}`} data-testid="step-row" data-step={step.id} data-compact className="scroll-mt-4">
        <div className={cn('flex min-h-9 flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-dashed bg-card/50 px-3 py-1.5')}>
          {head}
          {note && <span className="text-xs text-muted-foreground">{note}</span>}
          {step.node_type === 'end' && pr && (
            <a href={pr.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">
              PR #{pr.number}<ExternalLinkIcon className="size-3" aria-hidden />
            </a>
          )}
          {step.node_type === 'end' && !pr && step.summary && <span className="min-w-0 truncate text-xs text-muted-foreground">{step.summary}</span>}
          <span className="ml-auto flex items-center gap-2">
            {row.chip && <Chip chip={row.chip} />}
            {step.status === 'running' && <span className="text-xs text-status-active-text">running</span>}
          </span>
        </div>
        {expandable && step.error && <p role="alert" className="mt-1 rounded-md border border-status-fail/30 bg-status-fail/8 px-3 py-1.5 text-xs">{step.error.message}</p>}
      </li>
    )
  }

  const expandable = availableTabs(step).length > 0 || step.node_type === 'findings_check' || !!step.error || step.node_type === 'research' || step.node_type === 'review' || !!step.repair || (step.node_type === 'check' && (!!step.baseline || step.status === 'skipped'))
  const skipped = step.status === 'skipped'
  const panelId = `panel-${step.id}`
  return (
    <li id={`step-${step.id}`} data-testid="step-row" data-step={step.id} className="scroll-mt-4">
      <div className={cn('overflow-hidden rounded-lg border bg-card transition-shadow', skipped && 'border-dashed bg-card/50', step.node_type === 'repair' && 'border-status-warn/30', expanded && 'shadow-sm ring-1 ring-foreground/5', step.status === 'running' && 'border-status-active/40', step.status === 'waiting' && 'border-brand/50', step.status === 'failed' && 'border-status-fail/40')}>
        <button
          type="button"
          data-testid="step-toggle"
          aria-expanded={expandable ? expanded : undefined}
          aria-controls={expandable && expanded ? panelId : undefined}
          disabled={!expandable}
          onClick={() => onToggle(step.id)}
          className={cn('grid w-full grid-cols-[minmax(0,1fr)] gap-x-4 gap-y-0 px-3 py-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset enabled:hover:bg-muted/40', TRACK)}
        >
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              {head}
              {step.max_attempts != null && step.max_attempts > 1 && (
                <Badge variant="outline" className="h-[18px] px-1.5 font-mono text-[10.5px] font-normal text-muted-foreground">attempt {step.attempt}/{step.max_attempts}</Badge>
              )}
              {step.max_attempts == null && step.attempt > 1 && (
                <Badge variant="outline" className="h-[18px] px-1.5 font-mono text-[10.5px] font-normal text-muted-foreground">attempt {step.attempt}</Badge>
              )}
              {step.wall_mode && (step.wall_blocked ?? 0) > 0 && (
                <Hint focusable={false} text={step.wall_mode === 'on' ? 'The wall blocked programs of this step from reaching mifal or the owner’s logins, on purpose.' : 'Report only: nothing was blocked. The wall would have blocked this many tries.'}>
                  <Badge data-testid="wall-count" variant="outline" className="h-[18px] px-1.5 font-mono text-[10.5px] font-normal text-status-warn-text">
                    {step.wall_mode === 'on' ? `wall blocked ${step.wall_blocked}` : `wall would block ${step.wall_blocked}`}
                  </Badge>
                </Hint>
              )}
              {step.role && !step.node_name.toLowerCase().startsWith(step.role) && step.node_type !== 'repair' && <RoleChip role={step.role} />}
              {step.node_type === 'check' && !skipped && <CheckSourceChip step={step} className="max-sm:hidden" />}
              {step.node_type === 'check' && <FailureCategoryBadge category={step.failure_category} base={base} />}
              <span className="ml-auto flex shrink-0 items-center gap-2">
                {step.shallow && <ShallowBadge />}
                {skipped && step.node_type === 'agent' && (
                  <Badge data-testid="skipped-badge" variant="outline" className="h-[18px] px-1.5 py-0 text-[10.5px] font-normal text-muted-foreground">skipped</Badge>
                )}
                {step.agent?.split('/').pop() === 'agent-spec.md' && <SpecMet ticket={ticket} seq={seq} step={step} />}
                {step.verdict ? <VerdictChip verdict={step.verdict} /> : row.chip ? <Chip chip={row.chip} /> : null}
                {expandable && <ChevronRightIcon className={cn('size-4 text-muted-foreground transition-transform motion-reduce:transition-none', expanded && 'rotate-90')} aria-hidden />}
              </span>
            </div>
            {step.node_type === 'research' && (step.agents?.length ?? 0) > 0 && <Swarm agents={step.agents!} />}
            <div className="flex items-baseline gap-3 pl-6">
              <Hint focusable={false} text={summaryText(step)}><span className={cn('min-w-0 flex-1 truncate text-xs', step.status === 'interrupted' ? 'text-status-warn-text' : 'text-muted-foreground')}>
                {summaryText(step) || <span className="opacity-60">&nbsp;</span>}
              </span></Hint>
              <span className="shrink-0 font-mono text-xs text-muted-foreground tabular-nums">{formatDuration(dur)}</span>
              {(step.cost_usd > 0 || totalTokens(step.tokens) > 0) && <Hint focusable={false} className="shrink-0" text={totalTokens(step.tokens) > 0 ? formatTokenSummary(step.tokens) : undefined}><span className={cn('shrink-0 font-mono text-xs text-muted-foreground tabular-nums', totalTokens(step.tokens) > 0 && 'underline decoration-dotted underline-offset-2')} data-testid="step-cost" aria-label={totalTokens(step.tokens) > 0 ? `${formatCost(step.cost_usd)}, ${formatTokenSummary(step.tokens)}` : undefined}>{formatCost(step.cost_usd)}</span></Hint>}
            </div>
          </div>
          <div className="hidden self-center @2xl:block"><Track row={row} axis={axis} /></div>
          <div className="col-span-full @2xl:hidden"><ThinBar row={row} /></div>
        </button>
        {step.node_type === 'check' && step.check_kind === 'test' && step.status === 'running' && (
          <div className="px-3 pb-2">
            {step.waiting_on?.kind === 'baseline'
              ? <BaselineWait waiting={step.waiting_on} now={now} />
              : <LiveStepProgress ticket={ticket} seq={seq} step={step} now={now} estimateMs={estimateMs} seed={progressSeed} />}
          </div>
        )}
        {expanded && expandable && (
          <div id={panelId} className="border-t bg-background/40 px-3 py-3">
            <StepDetailPanel ticket={ticket} seq={seq} step={step} base={base} prUrl={pr?.url ?? null} decisionChanges={decisionChanges} coderTip={coderTip} coderRan={coderRan} tipEffort={tipEffort} tipModel={tipModel} plannerBoost={plannerBoost} modelChange={modelChanges?.find((c) => c.first_step === step.id) ?? null} />
          </div>
        )}
      </div>
      <LaneSteps steps={laneSteps} />
    </li>
  )
})

/** #1583: the newest step that a lane step names: the lane's steps are drawn under it. */
function laneRowOf(steps: StepRecord[], lane: LaneStep[] | undefined): string | null {
  const ids = new Set((lane ?? []).map((s) => s.step).filter((x): x is string => !!x))
  let best: StepRecord | null = null
  for (const s of steps) if (ids.has(s.id) && (best === null || s.index > best.index)) best = s
  return best?.id ?? null
}

interface TimelineProps {
  detail: RunDetail
  expanded: Set<string>
  onToggle: (id: string) => void
}

export function Timeline({ detail, expanded, onToggle }: TimelineProps) {
  const r = detail.record
  const live = r.status === 'running'
  const now = useNow(live)
  const tl = useMemo(() => buildTimeline(detail, now), [detail, now])

  // the latest Coder handoff that departs from the plan's decisions (#621)
  const decisionChanges = useMemo<DecisionChange[]>(() => {
    const coders = r.steps.filter((s) => s.role === 'coder' && s.handoff != null).sort((a, b) => a.index - b.index)
    return coders.at(-1)?.handoff?.decision_changes ?? []
  }, [r.steps])
  const coderRan = useMemo(() => lastCoderRun(r.steps), [r.steps])
  // segments: a parallel group is rendered inside one bracket
  const segments = useMemo(() => {
    const out: { key: string; rows: TimelineRow[]; group: boolean }[] = []
    for (const row of tl.rows) {
      const last = out[out.length - 1]
      if (row.groupPos !== 'only' && last?.group && row.groupPos !== 'first') last.rows.push(row)
      else out.push({ key: row.step.id, rows: [row], group: row.groupPos !== 'only' })
    }
    return out
  }, [tl.rows])

  const laneRow = laneRowOf(r.steps, r.lane_steps)
  if (r.steps.length === 0 && !r.setup) return <p className="py-8 text-center text-sm text-muted-foreground">No steps yet.</p>

  const renderRow = (row: TimelineRow) => (
    <StepRow
      key={row.step.id}
      row={row}
      now={row.running ? now : null}
      axis={tl.axis}
      expanded={expanded.has(row.step.id)}
      onToggle={onToggle}
      ticket={r.ticket}
      seq={r.seq}
      pr={r.pr}
      base={r.base_branch}
      decisionChanges={decisionChanges}
      coderTip={r.coder_tip}
      coderRan={coderRan}
      tipEffort={r.tip_effort}
      tipModel={r.tip_model}
      plannerBoost={r.planner_boost}
      modelChanges={r.model_changes}
      estimateMs={detail.step_estimates?.[row.step.node_id] ?? null}
      progressSeed={detail.step_progress?.[row.step.id] ?? null}
      laneSteps={row.step.id === laneRow ? r.lane_steps : undefined}
    />
  )
  return (
    <div data-testid="timeline">
      <div className={cn('mb-1.5 hidden gap-x-4 px-3 @2xl:grid', TRACK)} aria-hidden>
        <span />
        <div className="relative h-4 text-[10.5px] text-muted-foreground">
          {tl.axis.map((t, i) => (
            <span key={t.pct} className={cn('absolute font-mono tabular-nums', i === 0 ? '' : '-translate-x-1/2')} style={{ left: `${t.pct}%` }}>{t.label}</span>
          ))}
        </div>
      </div>
      {r.setup && <div className="mb-1.5"><SetupRow setup={r.setup} ticket={r.ticket} seq={r.seq} /></div>}
      {r.steps.length === 0 && <p className="py-6 text-center text-sm text-muted-foreground">No steps yet.</p>}
      <ol className="space-y-1.5">
        {segments.map((seg) =>
          seg.group ? (
            <li key={seg.key} data-testid="parallel-group">
              <p className="mb-1 flex items-center gap-1 pl-1 text-[10.5px] font-medium tracking-wide text-node-join uppercase">
                <GitForkIcon className="size-3" aria-hidden /> parallel · {seg.rows.length}
              </p>
              <ol className="ml-1 space-y-1.5 rounded-l-md border-l-2 border-node-join/45 pl-2.5">{seg.rows.map(renderRow)}</ol>
            </li>
          ) : (
            renderRow(seg.rows[0])
          ),
        )}
      </ol>
    </div>
  )
}
