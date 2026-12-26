import { memo, useSyncExternalStore } from 'react'
import type { DashLane, MergeStageRecord, MergeStageStep } from '@/lib/api/types'
import { formatCost, formatDuration } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { fmtDateTime, stageSpan, stageStepFractions } from './lib/layout'
import { stageBg, stageStatusLabel, STAGE_STEP_BG, laneLabel } from './style'

export function stageLabel(lane: Pick<DashLane, 'issue_number' | 'explore' | 'title'>, stage: MergeStageRecord): string {
  return `${laneLabel(lane)} ${lane.title}, merge stage ${stage.n}, ${stageStatusLabel(stage)}`
}

const COARSE = '(pointer: coarse)'
function subscribeCoarse(cb: () => void): () => void {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return () => undefined
  const mq = window.matchMedia(COARSE)
  mq.addEventListener?.('change', cb)
  return () => mq.removeEventListener?.('change', cb)
}
const coarseNow = (): boolean => typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(COARSE).matches

export interface StageBarProps {
  lane: DashLane
  stage: MergeStageRecord
  x: number
  w: number
  now: number
  /** the step under the pointer or focus */
  activeStep: string | null
  onOpen: (lane: DashLane, stage: MergeStageRecord) => void
  /** the right edge of the last run bar that starts before this stage (px), or -Infinity */
  after: number
  onActive: (lane: DashLane, stage: MergeStageRecord, step: MergeStageStep | null, el: HTMLElement | null) => void
}

/** One merge stage after the runs of its lane: a group of step segments in the merge colour. With a mouse and keyboard
 * each step is a focusable button (hover or focus shows its card); a click opens the task's merge details. On a touch
 * screen the whole bar is one button of at least 44 x 44 px that opens the same details, and the steps only colour it. */
export const StageBar = memo(function StageBar({ lane, stage, after, x, w, now, activeStep, onOpen, onActive }: StageBarProps) {
  const segs = stageStepFractions(stage, now)
  const coarse = useSyncExternalStore(subscribeCoarse, coarseNow, () => false)
  // on a touch screen the bar is a 44 px button: it starts after the run bar before it, so the two targets never overlap
  const shift = coarse && after + 2 > x ? after + 2 : x
  return (
    <div
      role="group"
      data-testid="stage-bar"
      data-lane={lane.key}
      data-n={stage.n}
      data-status={stage.status}
      aria-label={stageLabel(lane, stage)}
      className={cn(
        'absolute top-1/2 h-6 -translate-y-1/2 overflow-hidden rounded-md bg-stage-merge/15',
        coarse && 'h-11 min-w-11',
        stage.status === 'failed' && 'ring-1 ring-status-fail/70',
        stage.status === 'running' && 'motion-safe:animate-pulse',
      )}
      style={{ left: shift, width: Math.max(w - (shift - x), 0) }}
    >
      {segs.length === 0 && <span aria-hidden className={cn('absolute inset-0 opacity-70', stageBg(stage))} />}
      {coarse && (
        <button
          type="button"
          data-testid="stage-open"
          aria-label={stageLabel(lane, stage)}
          onClick={() => onOpen(lane, stage)}
          className="absolute inset-0 z-10 outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
      )}
      {segs.map(({ step, left, width }) => coarse ? (
        <span
          key={step.name}
          aria-hidden
          data-testid="stage-step"
          data-step={step.name}
          data-status={step.status}
          className={cn('absolute inset-y-0 min-w-[3px] border-r border-background/60', STAGE_STEP_BG[step.status])}
          style={{ left: `${left * 100}%`, width: `${width * 100}%` }}
        />
      ) : (
        <button
          key={step.name}
          type="button"
          data-testid="stage-step"
          data-step={step.name}
          data-status={step.status}
          aria-label={`${stageLabel(lane, stage)}: ${step.name}, ${step.status}`}
          onClick={() => onOpen(lane, stage)}
          onPointerEnter={(e) => onActive(lane, stage, step, e.currentTarget)}
          onPointerLeave={() => onActive(lane, stage, null, null)}
          onFocus={(e) => onActive(lane, stage, step, e.currentTarget)}
          onBlur={() => onActive(lane, stage, null, null)}
          className={cn(
            'absolute inset-y-0 min-w-[3px] border-r border-background/60 outline-none hover:brightness-110 focus-visible:ring-2 focus-visible:ring-ring',
            STAGE_STEP_BG[step.status],
            activeStep === step.name && 'brightness-125',
          )}
          style={{ left: `${left * 100}%`, width: `${width * 100}%` }}
        />
      ))}
    </div>
  )
})

/** The hover/focus card of a stage step: the step, its duration and its detail (a failure's reason). */
export function StageCard({ lane, stage, step, rect, now }: { lane: DashLane; stage: MergeStageRecord; step: MergeStageStep; rect: DOMRect; now: number }) {
  const a = step.started_at ? Date.parse(step.started_at) : NaN
  const b = step.finished_at ? Date.parse(step.finished_at) : now
  const [stageStart] = stageSpan(stage, now)
  const vw = typeof window === 'undefined' ? 1200 : window.innerWidth
  const left = Math.min(Math.max(8, rect.left + rect.width / 2 - 130), vw - 268)
  const below = rect.top < 170
  return (
    <div
      role="tooltip"
      data-testid="stage-card"
      className="pointer-events-none fixed z-50 w-64 rounded-lg bg-popover p-2.5 text-xs text-popover-foreground shadow-md ring-1 ring-foreground/10"
      style={{ left, top: below ? rect.bottom + 6 : undefined, bottom: below ? undefined : window.innerHeight - rect.top + 6 }}
    >
      <div className="flex items-baseline gap-1.5">
        <span className="font-semibold tabular-nums">{laneLabel(lane)}</span>
        <span className="truncate">{lane.title}</span>
      </div>
      <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 tabular-nums">
        <dt className="text-muted-foreground">Merge</dt>
        <dd>#{stage.n} · PR #{stage.pr} · {stageStatusLabel(stage)}</dd>
        <dt className="text-muted-foreground">Step</dt>
        <dd>{step.name} · {step.status}</dd>
        <dt className="text-muted-foreground">Duration</dt>
        <dd>{Number.isNaN(a) ? '—' : formatDuration(Math.max(0, b - a))}</dd>
        <dt className="text-muted-foreground">Started</dt>
        <dd>{fmtDateTime(step.started_at ?? stageStart)}</dd>
        {stage.cost_usd > 0 && (<><dt className="text-muted-foreground">Stage cost</dt><dd>{formatCost(stage.cost_usd)}</dd></>)}
        {step.detail && (<><dt className="text-muted-foreground">{step.status === 'failed' ? 'Reason' : 'Detail'}</dt><dd className="break-words whitespace-pre-wrap">{step.detail}</dd></>)}
      </dl>
    </div>
  )
}
