import { StatusDot, STATUS_META } from '@/components/run-status'
import type { DashLane, DashRun, MergeStageRecord } from '@/lib/api/types'
import { formatCost, formatDuration } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { groupByDay, laneTicket, runSpan, stageSpan, stageStepFractions, stepFractions } from './lib/layout'
import { BAR_BG, stageBg, stageStatusLabel, STAGE_STEP_BG, KindIcon, kindInfo, laneLabel, roleColor, BoardChip } from './style'

/** Steps as a thin strip: segments in order with their share of the run's time (role colours). */
export function MiniSteps({ run, now }: { run: DashRun; now: number }) {
  const segs = stepFractions(run, now)
  return (
    <div aria-hidden className="relative h-1.5 w-full overflow-hidden rounded-full bg-muted">
      {segs.length === 0 ? <span className={cn('absolute inset-0 opacity-60', BAR_BG[run.status])} /> : segs.map((s) => (
        <span key={s.id} className={cn('absolute inset-y-0', roleColor(s.role))} style={{ left: `${s.left * 100}%`, width: `${s.width * 100}%` }} />
      ))}
    </div>
  )
}

/** Below md the timeline is a vertical list grouped by day; tapping a row opens the bottom sheet. */
export function MobileList({ lanes, now, selected, onSelect, onOpenStage }: { lanes: DashLane[]; now: number; selected: string | null; onSelect: (lane: DashLane, run: DashRun) => void; onOpenStage?: (lane: DashLane, stage: MergeStageRecord) => void }) {
  const groups = groupByDay(lanes, now)
  const stages = lanes.flatMap((lane) => lane.stages.map((stage) => ({ lane, stage }))).sort((x, y) => stageSpan(y.stage, now)[0] - stageSpan(x.stage, now)[0])
  return (
    <div data-testid="mobile-list" className="flex flex-col gap-4">
      {groups.map((g) => (
        <section key={g.day} aria-label={g.label}>
          <h2 className="sticky top-[calc(3.5rem+var(--safe-top))] z-10 -mx-1 bg-background/90 px-1 py-1.5 text-xs font-semibold text-muted-foreground backdrop-blur">{g.label}</h2>
          <ul className="overflow-hidden rounded-xl border bg-card">
            {g.items.map(({ lane, run }) => {
              const key = `${lane.repo}:${laneTicket(lane)}:${run.seq}`
              return (
                <li key={key} className="border-b last:border-b-0">
                  <button
                    type="button"
                    data-testid="mobile-run-row"
                    data-status={run.status}
                    aria-label={`${laneLabel(lane)} ${lane.title}, ${kindInfo(run).label}, ${STATUS_META[run.status].label}`}
                    onClick={() => onSelect(lane, run)}
                    className={cn('flex min-h-14 w-full flex-col gap-1.5 px-3 py-2.5 text-left outline-none active:bg-muted focus-visible:bg-muted', selected === key && 'bg-muted')}
                  >
                    <div className="flex items-center gap-2">
                      <StatusDot status={run.status} />
                      <span className="text-xs font-semibold tabular-nums">{laneLabel(lane)}</span>
                      <span className="min-w-0 flex-1 truncate text-sm">{lane.title}</span>
                      <KindIcon run={run} className="text-muted-foreground" />
                    </div>
                    <div className="flex items-center gap-2 text-xs text-muted-foreground tabular-nums">
                      <span className="font-medium">{STATUS_META[run.status].label}</span>
                      <span>· {formatDuration(run.duration_ms ?? runSpan(run, now)[1] - runSpan(run, now)[0])}</span>
                      <span>· {formatCost(run.cost_usd)}</span>
                      <BoardChip lane={lane} className="ml-auto" />
                    </div>
                    <MiniSteps run={run} now={now} />
                  </button>
                </li>
              )
            })}
          </ul>
        </section>
      ))}
      {stages.length > 0 && (
        <section aria-label="Merges">
          <h2 className="sticky top-[calc(3.5rem+var(--safe-top))] z-10 -mx-1 bg-background/90 px-1 py-1.5 text-xs font-semibold text-muted-foreground backdrop-blur">Merges</h2>
          <ul className="overflow-hidden rounded-xl border bg-card">
            {stages.map(({ lane, stage }) => {
              const [a, b] = stageSpan(stage, now)
              return (
                <li key={`${lane.key}:${stage.n}`} className="border-b last:border-b-0">
                  <button
                    type="button"
                    data-testid="mobile-stage-row"
                    data-status={stage.status}
                    aria-label={`${laneLabel(lane)} ${lane.title}, merge stage ${stage.n}, ${stageStatusLabel(stage)}`}
                    onClick={() => onOpenStage?.(lane, stage)}
                    className="flex min-h-14 w-full flex-col gap-1.5 px-3 py-2.5 text-left outline-none active:bg-muted focus-visible:bg-muted"
                  >
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold tabular-nums">{laneLabel(lane)}</span>
                      <span className="min-w-0 flex-1 truncate text-sm">{lane.title}</span>
                    </div>
                    <div className="flex items-center gap-2 text-xs text-muted-foreground tabular-nums">
                      <span className="font-medium">{stageStatusLabel(stage)}</span>
                      <span>· {formatDuration(b - a)}</span>
                      <span>· {formatCost(stage.cost_usd)}</span>
                      <BoardChip lane={lane} className="ml-auto" />
                    </div>
                    <div aria-hidden className="relative h-1.5 w-full overflow-hidden rounded-full bg-muted">
                      {stage.steps.length === 0 && <span className={cn('absolute inset-0 opacity-60', stageBg(stage))} />}
                      {stageStepFractions(stage, now).map(({ step, left, width }) => (
                        <span key={step.name} className={cn('absolute inset-y-0 min-w-[2px]', STAGE_STEP_BG[step.status])} style={{ left: `${left * 100}%`, width: `${width * 100}%` }} />
                      ))}
                    </div>
                  </button>
                </li>
              )
            })}
          </ul>
        </section>
      )}
    </div>
  )
}
