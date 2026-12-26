import { memo } from 'react'
import { StatusIcon, STATUS_META } from '@/components/run-status'
import type { DashLane, DashRun } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { stepFractions, waitedFractions } from './lib/layout'
import { BAR_BG, KindIcon, kindInfo, laneLabel, roleColor } from './style'

const HATCH = 'repeating-linear-gradient(135deg, color-mix(in oklab, var(--background) 60%, transparent) 0 3px, transparent 3px 7px)'

/** Statuses whose fill is dark enough for white text; the lighter fills get dark text (AA contrast). */
const LIGHT_TEXT = new Set<DashRun['status']>(['running', 'succeeded', 'failed'])

export function barLabel(lane: Pick<DashLane, 'issue_number' | 'explore' | 'title'>, run: DashRun): string {
  return `${laneLabel(lane)} ${lane.title}, ${kindInfo(run).label} run ${run.seq}, ${STATUS_META[run.status].label}`
}

export interface RunBarProps {
  lane: DashLane
  run: DashRun
  x: number
  w: number
  now: number
  selected: boolean
  /** hovered or focused: reveals the step segments */
  active: boolean
  onSelect: (lane: DashLane, run: DashRun) => void
  onActive: (lane: DashLane, run: DashRun, el: HTMLElement | null) => void
}

/** One run on the timeline: a focusable button coloured by status, hatched while waiting for you. */
export const RunBar = memo(function RunBar({ lane, run, x, w, now, selected, active, onSelect, onActive }: RunBarProps) {
  const waited = waitedFractions(run, now)
  const steps = active ? stepFractions(run, now) : []
  const live = !run.finished_at && (run.status === 'running' || run.status === 'queued' || run.status === 'waiting')
  return (
    <button
      type="button"
      data-testid="run-bar"
      data-lane={lane.key}
      data-seq={run.seq}
      data-status={run.status}
      aria-label={barLabel(lane, run)}
      aria-pressed={selected}
      onClick={() => onSelect(lane, run)}
      onPointerEnter={(e) => onActive(lane, run, e.currentTarget)}
      onPointerLeave={() => onActive(lane, run, null)}
      onFocus={(e) => onActive(lane, run, e.currentTarget)}
      onBlur={() => onActive(lane, run, null)}
      className={cn(
        'absolute top-1/2 flex h-6 -translate-y-1/2 items-center gap-1 overflow-hidden rounded-md text-left text-[11px] font-medium outline-none',
        'ring-offset-1 ring-offset-background transition-shadow hover:brightness-110 focus-visible:ring-2 focus-visible:ring-ring',
        BAR_BG[run.status],
        LIGHT_TEXT.has(run.status) ? 'text-white dark:text-background' : 'text-black/85',
        selected && 'ring-2 ring-foreground',
        live && 'motion-safe:transition-[width] motion-safe:duration-1000 motion-safe:ease-linear',
      )}
      style={{ left: x, width: w }}
    >
      {waited.map((s, i) => (
        <span key={i} aria-hidden className="pointer-events-none absolute inset-y-0" style={{ left: `${s.left * 100}%`, width: `${s.width * 100}%`, backgroundImage: HATCH }} />
      ))}
      {steps.map((s) => (
        <span
          key={s.id}
          aria-hidden
          className={cn('pointer-events-none absolute inset-y-0 border-r border-background/60', roleColor(s.role), s.status === 'failed' && 'opacity-90')}
          style={{ left: `${s.left * 100}%`, width: `${s.width * 100}%` }}
        />
      ))}
      {w >= 30 && (
        // stays in the DOM while hovered (only hidden): a span that unmounts between pointer down and up swallows the click
        <span className={cn('pointer-events-none relative flex min-w-0 items-center gap-1 px-1.5', active && 'invisible')}>
          <StatusIcon status={run.status} className="size-3 text-current" />
          {w >= 64 && <KindIcon run={run} className="size-3" />}
          {w >= 96 && <span className="truncate tabular-nums">{kindInfo(run).label} #{run.seq}</span>}
        </span>
      )}
    </button>
  )
})
