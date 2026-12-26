import { Hint } from '@/components/hint'
import { MinusIcon, PlusIcon, StepForwardIcon, TriangleAlertIcon } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { StatusIcon, STATUS_META } from '@/components/run-status'
import { Button } from '@/components/ui/button'
import type { DashLane, DashRun, MergeStageRecord, MergeStageStep } from '@/lib/api/types'
import { formatCost, formatDuration } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import {
  DAY, WEEK, barRect, clampSpan, clampView, daySeparators, fmtDateTime, isNowVisible, laneTicket, panBy, pinRunning, runSpan, spanOf, stageRect, ticks, viewFromSpan,
  visibleRange, xOf, zoomAround, type View,
} from './lib/layout'
import { RunBar } from './RunBar'
import { StageBar, StageCard } from './StageBar'
import { BoardChip, KindIcon, kindInfo, laneLabel } from './style'

export const ROW_H = 44
const AXIS_H = 32
const LABEL_W = 'w-48 lg:w-60'

export interface TimelineProps {
  lanes: DashLane[]
  now: number
  /** the filter window; panning is clamped to it (plus a margin) */
  from: number
  to: number
  /** true when the window ends "now" (rolling), so the view can follow now */
  rolling: boolean
  /** changes when the window changes, which resets the view */
  fitKey: string
  selected: string | null
  onSelect: (lane: DashLane, run: DashRun) => void
  /** a click on a merge stage: open the task's merge details */
  onOpenStage?: (lane: DashLane, stage: MergeStageRecord) => void
}

interface Pan { start: number; spanMs: number; following: boolean }

/** Gantt swimlanes: one lane per ticket, bars from start to finish. Hand-rolled; pan, zoom and row windowing are local. */
export function Timeline({ lanes: rawLanes, now, from, to, rolling, fitKey, selected, onSelect, onOpenStage }: TimelineProps) {
  const lanes = useMemo(() => pinRunning(rawLanes), [rawLanes])
  const areaRef = useRef<HTMLDivElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [scrollTop, setScrollTop] = useState(0)
  const [viewportH, setViewportH] = useState(0)
  const winLen = Math.max(to - from, 1)
  const fitSpan = winLen * 1.05
  const maxSpan = Math.max(WEEK, fitSpan)
  const [pan, setPan] = useState<Pan>(() => ({ start: rolling ? 0 : from - fitSpan * 0.025, spanMs: clampSpan(fitSpan, maxSpan), following: rolling }))
  const [hover, setHover] = useState<{ lane: DashLane; run: DashRun; rect: DOMRect } | null>(null)
  const [stageHover, setStageHover] = useState<{ lane: DashLane; stage: MergeStageRecord; step: MergeStageStep; rect: DOMRect } | null>(null)

  // measure
  useLayoutEffect(() => {
    const el = areaRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(() => setWidth(el.clientWidth))
    ro.observe(el)
    setWidth(el.clientWidth)
    return () => ro.disconnect()
  }, [])
  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(() => setViewportH(el.clientHeight))
    ro.observe(el)
    setViewportH(el.clientHeight)
    return () => ro.disconnect()
  }, [])

  // a new window resets the view to fit it
  const lastFit = useRef(fitKey)
  useEffect(() => {
    if (lastFit.current === fitKey) return
    lastFit.current = fitKey
    setPan({ start: rolling ? 0 : from - fitSpan * 0.025, spanMs: clampSpan(fitSpan, maxSpan), following: rolling })
  }, [fitKey, rolling, from, fitSpan, maxSpan])

  const w = width || 800
  const view: View = useMemo(() => {
    const start = pan.following ? now - pan.spanMs * 0.97 : pan.start
    return clampView(viewFromSpan(start, pan.spanMs, w), w, from, rolling ? now : to)
  }, [pan, now, w, from, to, rolling])
  const viewEnd = view.start + spanOf(view, w)

  const commit = useCallback((v: View, following = false) => setPan({ start: v.start, spanMs: spanOf(v, w), following }), [w])

  // wheel: ctrl/pinch zooms, horizontal / shift pans, plain vertical scroll stays native
  const viewRef = useRef(view)
  useLayoutEffect(() => { viewRef.current = view })
  useEffect(() => {
    const el = areaRef.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      const v = viewRef.current
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault()
        const x = e.clientX - el.getBoundingClientRect().left
        commit(zoomAround(v, Math.exp(-e.deltaY * 0.01), x, w, maxSpan), false)
      } else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
        e.preventDefault()
        commit(panBy(v, -(e.deltaX || e.deltaY)))
      }
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [commit, w, maxSpan])

  // drag to pan (mouse and touch; touch keeps vertical scrolling via touch-action: pan-y)
  const drag = useRef<{ x: number; start: number; moved: boolean; id: number } | null>(null)
  const justDragged = useRef(false)
  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return
    drag.current = { x: e.clientX, start: view.start, moved: false, id: e.pointerId }
  }
  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current
    if (!d) return
    const dx = e.clientX - d.x
    if (!d.moved && Math.abs(dx) < 4) return
    if (!d.moved) {
      d.moved = true
      ;(e.currentTarget as HTMLElement).setPointerCapture?.(d.id)
      setHover(null)
      setStageHover(null)
    }
    commit({ start: d.start - dx * view.msPerPx, msPerPx: view.msPerPx })
  }
  const endDrag = () => {
    if (drag.current?.moved) {
      justDragged.current = true
      setTimeout(() => { justDragged.current = false }, 0)
    }
    drag.current = null
  }
  const swallowClick = (e: React.MouseEvent) => {
    if (justDragged.current) {
      e.stopPropagation()
      e.preventDefault()
      justDragged.current = false
    }
  }

  const zoom = (f: number) => commit(zoomAround(view, f, w / 2, w, maxSpan), pan.following)
  const onKeyDown = (e: React.KeyboardEvent) => {
    setHover(null)
    setStageHover(null)
    if (e.key === 'ArrowLeft') { commit(panBy(view, w * 0.2)); e.preventDefault() }
    else if (e.key === 'ArrowRight') { commit(panBy(view, -w * 0.2)); e.preventDefault() }
    else if (e.key === '+' || e.key === '=') zoom(1.5)
    else if (e.key === '-') zoom(1 / 1.5)
  }

  const onActive = useCallback((lane: DashLane, run: DashRun, el: HTMLElement | null) => {
    setHover((h) => {
      if (!el) return h && h.lane === lane && h.run === run ? null : h
      return { lane, run, rect: el.getBoundingClientRect() }
    })
  }, [])

  const onStageActive = useCallback((lane: DashLane, stage: MergeStageRecord, step: MergeStageStep | null, el: HTMLElement | null) => {
    setStageHover((h) => {
      if (!el || !step) return h && h.lane === lane && h.stage === stage ? null : h
      return { lane, stage, step, rect: el.getBoundingClientRect() }
    })
  }, [])
  const openStage = useCallback((lane: DashLane, stage: MergeStageRecord) => onOpenStage?.(lane, stage), [onOpenStage])

  const [first, last] = visibleRange(scrollTop, viewportH || 600, ROW_H, lanes.length)
  const axis = useMemo(() => ticks(view.start, viewEnd, view.msPerPx), [view, viewEnd])
  const seps = useMemo(() => daySeparators(view.start, viewEnd), [view, viewEnd])
  const nowX = xOf(now, view)
  const bodyH = lanes.length * ROW_H
  const spanDays = spanOf(view, w) / DAY

  return (
    <section aria-label="Ticket timeline" data-testid="timeline" className="overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
        <h2 className="text-sm font-semibold">Timeline</h2>
        <span className="text-xs text-muted-foreground tabular-nums">{lanes.length} ticket{lanes.length === 1 ? '' : 's'} · showing {spanDays >= 2 ? `${Math.round(spanDays)} days` : `${Math.round(spanOf(view, w) / 3_600_000)} h`}</span>
        <div className="ml-auto flex items-center gap-1">
          {!isNowVisible(now, view, w) && (
            <Button data-testid="jump-to-now" size="sm" variant="outline" onClick={() => setPan((p) => ({ ...p, following: true }))}>
              <StepForwardIcon /> Jump to now
            </Button>
          )}
          <Button size="icon-sm" variant="ghost" aria-label="Zoom out" onClick={() => zoom(1 / 1.5)}><MinusIcon /></Button>
          <Button size="icon-sm" variant="ghost" aria-label="Zoom in" onClick={() => zoom(1.5)}><PlusIcon /></Button>
        </div>
      </div>
      <div ref={scrollRef} onScroll={(e) => { setHover(null); setStageHover(null); setScrollTop(e.currentTarget.scrollTop) }} className="relative max-h-[min(70dvh,56rem)] overflow-y-auto overflow-x-hidden">
        <div className="flex">
          {/* labels */}
          <div className={cn('sticky left-0 z-20 shrink-0 border-r bg-card', LABEL_W)}>
            <div className="sticky top-0 z-10 border-b bg-card px-3 text-[11px] font-medium text-muted-foreground" style={{ height: AXIS_H, lineHeight: `${AXIS_H}px` }}>Ticket</div>
            <div className="relative" style={{ height: bodyH }}>
              {lanes.slice(first, last).map((lane, i) => (
                <div key={lane.key} data-testid="lane-label" className="absolute inset-x-0 flex flex-col justify-center gap-0.5 border-b px-3" style={{ top: (first + i) * ROW_H, height: ROW_H }}>
                  <div className="flex items-baseline gap-1.5">
                    <span className="shrink-0 text-xs font-semibold tabular-nums">{laneLabel(lane)}</span>
                    <Hint text={lane.title}><span className="truncate text-xs text-foreground/80">{lane.title}</span></Hint>
                  </div>
                  <BoardChip lane={lane} className="self-start" />
                </div>
              ))}
            </div>
          </div>
          {/* lanes */}
          <div
            ref={areaRef}
            tabIndex={0}
            role="group"
            aria-label="Run timeline. Arrow keys pan, plus and minus zoom."
            data-testid="timeline-area"
            onKeyDown={onKeyDown}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={endDrag}
            onPointerCancel={endDrag}
            onClickCapture={swallowClick}
            className="relative min-w-0 flex-1 cursor-grab touch-pan-y select-none outline-none focus-visible:ring-2 focus-visible:ring-ring/60 focus-visible:ring-inset active:cursor-grabbing"
          >
            <div className="sticky top-0 z-10 overflow-hidden border-b bg-card" style={{ height: AXIS_H }} aria-hidden>
              {axis.map((t) => (
                <span key={t.t} className={cn('absolute top-0 flex h-full items-center border-l pl-1.5 text-[11px] tabular-nums', t.major ? 'border-border font-medium text-foreground' : 'border-border/60 text-muted-foreground')} style={{ left: xOf(t.t, view) }}>
                  {t.label}
                </span>
              ))}
            </div>
            <div className="relative" style={{ height: bodyH }}>
              {axis.map((t) => <span key={t.t} aria-hidden className="absolute inset-y-0 w-px bg-border/40" style={{ left: xOf(t.t, view) }} />)}
              {seps.map((t) => <span key={t} aria-hidden data-testid="day-separator" className="absolute inset-y-0 w-px bg-border" style={{ left: xOf(t, view) }} />)}
              {lanes.slice(first, last).map((lane, i) => (
                <div key={lane.key} data-testid="lane" data-lane={lane.key} className="absolute inset-x-0 border-b border-border/60" style={{ top: (first + i) * ROW_H, height: ROW_H }}>
                  {lane.runs.map((run) => {
                    const r = barRect(run, now, view)
                    if (r.x + r.w < -2 || r.x > w + 2) return null
                    const x = Math.max(r.x, -2)
                    return (
                      <RunBar
                        key={run.seq}
                        lane={lane}
                        run={run}
                        x={x}
                        w={Math.min(r.w - (x - r.x), w + 4)}
                        now={now}
                        selected={selected === `${lane.repo}:${laneTicket(lane)}:${run.seq}`}
                        active={hover?.lane === lane && hover.run === run}
                        onSelect={onSelect}
                        onActive={onActive}
                      />
                    )
                  })}
                  {lane.stages.map((stage) => {
                    const r = stageRect(stage, now, view)
                    if (r.x + r.w < -2 || r.x > w + 2) return null
                    const x = Math.max(r.x, -2)
                    const after = Math.max(-Infinity, ...lane.runs.map((run) => barRect(run, now, view)).filter((b) => b.x <= r.x).map((b) => b.x + b.w))
                    return (
                      <StageBar
                        key={`stage-${stage.n}`}
                        lane={lane}
                        stage={stage}
                        after={after}
                        x={x}
                        w={Math.min(r.w - (x - r.x), w + 4)}
                        now={now}
                        activeStep={stageHover?.lane === lane && stageHover.stage === stage ? stageHover.step.name : null}
                        onOpen={openStage}
                        onActive={onStageActive}
                      />
                    )
                  })}
                </div>
              ))}
              {nowX >= 0 && nowX <= w && (
                <div data-testid="now-line" aria-hidden className="pointer-events-none absolute inset-y-0 z-10 w-px bg-brand" style={{ left: nowX }}>
                  <span className="absolute -top-px left-1/2 size-1.5 -translate-x-1/2 rounded-full bg-brand" />
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
      {stageHover && <StageCard lane={stageHover.lane} stage={stageHover.stage} step={stageHover.step} rect={stageHover.rect} now={now} />}
      {hover && <BarCard lane={hover.lane} run={hover.run} rect={hover.rect} now={now} />}
    </section>
  )
}

/** The hover/focus card of a bar: ticket, kind, status, duration, cost. */
function BarCard({ lane, run, rect, now }: { lane: DashLane; run: DashRun; rect: DOMRect; now: number }) {
  const [start, end] = runSpan(run, now)
  const k = kindInfo(run)
  const vw = typeof window === 'undefined' ? 1200 : window.innerWidth
  const left = Math.min(Math.max(8, rect.left + rect.width / 2 - 130), vw - 268)
  const below = rect.top < 150
  return (
    <div
      role="tooltip"
      data-testid="bar-card"
      className="pointer-events-none fixed z-50 w-64 rounded-lg bg-popover p-2.5 text-xs text-popover-foreground shadow-md ring-1 ring-foreground/10"
      style={{ left, top: below ? rect.bottom + 6 : undefined, bottom: below ? undefined : window.innerHeight - rect.top + 6 }}
    >
      <div className="flex items-baseline gap-1.5">
        <span className="font-semibold tabular-nums">{laneLabel(lane)}</span>
        <span className="truncate">{lane.title}</span>
      </div>
      <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 tabular-nums">
        <dt className="text-muted-foreground">Kind</dt>
        <dd className="flex items-center gap-1"><KindIcon run={run} /> {k.label} · run {run.seq}</dd>
        <dt className="text-muted-foreground">Status</dt>
        <dd className="flex items-center gap-1"><StatusIcon status={run.status} className="size-3.5" /> {STATUS_META[run.status].label}</dd>
        <dt className="text-muted-foreground">Duration</dt>
        <dd>{formatDuration(end - start - (run.waited_ms ?? 0))}{run.waited_ms > 0 && <span className="text-muted-foreground"> + {formatDuration(run.waited_ms)} waiting</span>}</dd>
        <dt className="text-muted-foreground">Cost</dt>
        <dd>{formatCost(run.cost_usd)}</dd>
        <dt className="text-muted-foreground">Started</dt>
        <dd>{fmtDateTime(start)}</dd>
      </dl>
    </div>
  )
}

export function TruncatedHint({ shown, total }: { shown: number; total: number }) {
  return (
    <div role="status" data-testid="truncated-hint" className="flex items-start gap-2 rounded-lg border border-status-warn/30 bg-status-warn/10 px-3 py-2 text-xs text-foreground">
      <TriangleAlertIcon aria-hidden className="mt-px size-3.5 shrink-0 text-status-warn-text" />
      <span>Showing the {shown} most recent tickets of {total}. Narrow the window or add a filter to see the rest.</span>
    </div>
  )
}
