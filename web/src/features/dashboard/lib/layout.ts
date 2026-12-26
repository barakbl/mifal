// Timeline geometry. Pure functions: time <-> pixels, bar rectangles, axis ticks, zoom, windowed rows, mobile grouping.
import type { DashLane, DashRun, MergeStageRecord, MergeStageStep } from '@/lib/api/types'

export const MIN = 60_000
export const HOUR = 3_600_000
export const DAY = 86_400_000
export const WEEK = 7 * DAY
export const MIN_SPAN = HOUR
/** Narrowest bar, so an instant or queued run stays visible and clickable. */
export const MIN_BAR_PX = 6

/** What the lane area shows: the time at its left edge and how many ms one pixel covers. */
export interface View { start: number; msPerPx: number }

export const spanOf = (v: View, width: number) => v.msPerPx * width
export const viewFromSpan = (start: number, spanMs: number, width: number): View => ({ start, msPerPx: spanMs / Math.max(1, width) })
export const xOf = (t: number, v: View) => (t - v.start) / v.msPerPx
export const tOf = (x: number, v: View) => v.start + x * v.msPerPx

/** Zoom limits: one hour up to one week (or the whole window when it is longer). */
export const clampSpan = (spanMs: number, maxSpan = WEEK) => Math.min(Math.max(spanMs, MIN_SPAN), Math.max(maxSpan, MIN_SPAN))

/** Keep the view inside [lo - slack, hi + slack], where slack is 5% of the span. */
export function clampView(v: View, width: number, lo: number, hi: number): View {
  const span = spanOf(v, width)
  const slack = span * 0.05
  const maxStart = hi + slack - span
  const minStart = lo - slack
  const start = maxStart < minStart ? minStart : Math.min(Math.max(v.start, minStart), maxStart)
  return { start, msPerPx: v.msPerPx }
}

/** Zoom by `factor` (> 1 zooms in) keeping the time under `anchorX` fixed. */
export function zoomAround(v: View, factor: number, anchorX: number, width: number, maxSpan = WEEK): View {
  const span = clampSpan(spanOf(v, width) / factor, maxSpan)
  const msPerPx = span / Math.max(1, width)
  const anchorT = tOf(anchorX, v)
  return { start: anchorT - anchorX * msPerPx, msPerPx }
}

export const panBy = (v: View, dxPx: number): View => ({ start: v.start - dxPx * v.msPerPx, msPerPx: v.msPerPx })

/** The view that ends at `now` (plus a little right margin) with the given span. */
export const viewEndingAt = (now: number, spanMs: number, width: number): View => {
  const start = now - spanMs * 0.97
  return viewFromSpan(start, spanMs, width)
}

export const isNowVisible = (now: number, v: View, width: number) => {
  const x = xOf(now, v)
  return x >= 0 && x <= width
}

const ts = (iso: string | null | undefined) => (iso ? Date.parse(iso) : NaN)

export const isOpen = (r: Pick<DashRun, 'status'>) => r.status === 'running' || r.status === 'queued' || r.status === 'waiting'

/** [startMs, endMs] of a run. Open runs end at `now`; a run that never started begins at its creation. */
export function runSpan(run: DashRun, now: number): [number, number] {
  const start = ts(run.started_at) || ts(run.created_at) || now
  const fin = ts(run.finished_at)
  const end = Number.isNaN(fin) ? now : fin
  return [start, Math.max(start, end)]
}

export interface BarRect { x: number; w: number; start: number; end: number; live: boolean }
export function barRect(run: DashRun, now: number, v: View): BarRect {
  const [start, end] = runSpan(run, now)
  const x = xOf(start, v)
  return { x, w: Math.max(MIN_BAR_PX, xOf(end, v) - x), start, end, live: !run.finished_at && isOpen(run) }
}

/** A merge stage as [startMs, endMs]; a running stage ends at `now`. */
export function stageSpan(stage: MergeStageRecord, now: number): [number, number] {
  const start = ts(stage.started_at) || now
  const fin = ts(stage.finished_at)
  return [start, Math.max(start, Number.isNaN(fin) ? now : fin)]
}

export const isStageOpen = (stage: Pick<MergeStageRecord, 'status'>) => stage.status === 'running'

export function stageRect(stage: MergeStageRecord, now: number, v: View): BarRect {
  const [start, end] = stageSpan(stage, now)
  const x = xOf(start, v)
  return { x, w: Math.max(MIN_BAR_PX, xOf(end, v) - x), start, end, live: isStageOpen(stage) }
}

/** A touch target is at least 44 px wide (the 2.75rem `min-width` of a button on a coarse pointer in index.css). */
export const TOUCH_BAR_PX = 44
/** The space kept between two touch bars of one lane. */
export const TOUCH_GAP_PX = 2

export interface LaneBars { runs: { run: DashRun; x: number; w: number }[]; stages: { stage: MergeStageRecord; x: number; w: number }[] }

/**
 * The final x and width of every bar in a lane. With a mouse these are the time-based rectangles, cut at the edges.
 * On a touch screen every bar is at least 44 px wide, so bars are spaced from left to right (each starts after the
 * real right edge of the one before), then pushed back inside the right edge from right to left (long bars shrink first).
 */
export function laneBars(lane: DashLane, now: number, view: View, width: number, coarse: boolean): LaneBars {
  type Item = { kind: 'run' | 'stage'; i: number; at: number; x: number; w: number }
  const items: Item[] = []
  const place = (kind: Item['kind'], i: number, r: BarRect) => {
    if (r.x + r.w < -2 || r.x > width + 2) return
    const x = Math.max(r.x, -2)
    items.push({ kind, i, at: r.x, x, w: Math.min(r.w - (x - r.x), width + 4) })
  }
  lane.runs.forEach((run, i) => place('run', i, barRect(run, now, view)))
  lane.stages.forEach((stage, i) => place('stage', i, stageRect(stage, now, view)))
  if (coarse) {
    const order = [...items].sort((a, b) => a.at - b.at || (a.kind === b.kind ? a.i - b.i : a.kind === 'run' ? -1 : 1))
    let prevRight = -Infinity
    for (const it of order) {
      const x = Math.max(it.x, prevRight + TOUCH_GAP_PX)
      it.w = Math.max(TOUCH_BAR_PX, it.x + it.w - x)
      it.x = x
      prevRight = x + it.w
    }
    let limit = width
    for (let k = order.length - 1; k >= 0; k--) {
      const it = order[k]
      if (it.x + it.w > limit) {
        it.x = Math.min(it.x, limit - TOUCH_BAR_PX)
        it.w = limit - it.x
      }
      limit = it.x - TOUCH_GAP_PX
    }
  }
  return {
    runs: items.filter((it) => it.kind === 'run').map((it) => ({ run: lane.runs[it.i], x: it.x, w: it.w })),
    stages: items.filter((it) => it.kind === 'stage').map((it) => ({ stage: lane.stages[it.i], x: it.x, w: it.w })),
  }
}

/** The steps of a stage as fractions of its bar (a step without a start is dropped; a running step ends at `now`). */
export function stageStepFractions(stage: MergeStageRecord, now: number): { step: MergeStageStep; left: number; width: number }[] {
  const [start, end] = stageSpan(stage, now)
  const len = end - start
  const out = []
  for (const step of stage.steps) {
    if (!step.started_at) continue
    const a = Math.max(start, Date.parse(step.started_at))
    const b = Math.min(end, step.finished_at ? Date.parse(step.finished_at) : now)
    out.push({ step, left: len > 0 ? (a - start) / len : 0, width: len > 0 ? Math.max(0, b - a) / len : 1 })
  }
  return out
}

/** The waited-for-you parts of a run as [startMs, endMs]. Review steps give their exact interval; without them the
 * recorded `waited_ms` is drawn at the end of the bar. */
export function waitedSegments(run: DashRun, now: number): [number, number][] {
  const [start, end] = runSpan(run, now)
  const segs: [number, number][] = []
  for (const s of run.steps) {
    if (s.node_type !== 'review' || !s.started_at) continue
    const a = Date.parse(s.started_at)
    const b = s.finished_at ? Date.parse(s.finished_at) : now
    if (b > a) segs.push([Math.max(a, start), Math.min(b, end)])
  }
  if (segs.length) return segs.filter(([a, b]) => b > a)
  if (run.status === 'waiting') return end > start ? [[Math.max(start, end - Math.max(run.waited_ms, 1)), end]] : []
  if (run.waited_ms > 0) return [[Math.max(start, end - run.waited_ms), end]]
  return []
}

export interface Seg { left: number; width: number }
/** Segments as fractions (0..1) of the bar's own span, for CSS percentages. */
export function waitedFractions(run: DashRun, now: number): Seg[] {
  const [start, end] = runSpan(run, now)
  const len = end - start
  if (len <= 0) return []
  return waitedSegments(run, now).map(([a, b]) => ({ left: (a - start) / len, width: (b - a) / len }))
}

/** Step segments as fractions of the bar. Running steps end at `now`; steps without a start are dropped. */
export function stepFractions(run: DashRun, now: number): { id: string; role: string | null; status: DashRun['steps'][number]['status']; left: number; width: number }[] {
  const [start, end] = runSpan(run, now)
  const len = end - start
  if (len <= 0) return []
  const out = []
  for (const s of run.steps) {
    if (!s.started_at || s.node_type === 'start' || s.node_type === 'end') continue
    const a = Math.max(start, Date.parse(s.started_at))
    const b = Math.min(end, s.finished_at ? Date.parse(s.finished_at) : now)
    if (!(b > a)) continue
    out.push({ id: s.id, role: s.role, status: s.status, left: (a - start) / len, width: (b - a) / len })
  }
  return out
}

export interface Tick { t: number; label: string; major: boolean }
const STEPS = [MIN, 5 * MIN, 15 * MIN, 30 * MIN, HOUR, 3 * HOUR, 6 * HOUR, 12 * HOUR, DAY, 2 * DAY, WEEK]

/** The smallest "nice" step that keeps ticks at least `minPx` apart. */
export function tickStep(msPerPx: number, minPx = 72): number {
  return STEPS.find((s) => s / msPerPx >= minPx) ?? WEEK
}

const startOfLocalDay = (t: number) => {
  const d = new Date(t)
  d.setHours(0, 0, 0, 0)
  return d.getTime()
}

/** Axis ticks over [start, end] in the browser's local time. Steps of a day or more snap to local midnights. */
export function ticks(start: number, end: number, msPerPx: number): Tick[] {
  const step = tickStep(msPerPx)
  const out: Tick[] = []
  if (step >= DAY) {
    let t = startOfLocalDay(start)
    const days = step / DAY
    while (t <= end) {
      if (t >= start) out.push({ t, label: fmtDay(t), major: true })
      const d = new Date(t)
      d.setDate(d.getDate() + days)
      t = d.getTime()
    }
    return out
  }
  const off = new Date(start).getTimezoneOffset() * MIN
  // snap in local time: shift by the offset, floor to the step, shift back
  for (let t = Math.floor((start - off) / step) * step + off; t <= end; t += step) {
    if (t < start) continue
    const d = new Date(t)
    const midnight = d.getHours() === 0 && d.getMinutes() === 0
    out.push({ t, label: midnight ? fmtDay(t) : fmtTime(t), major: midnight })
  }
  return out
}

export const fmtTime = (t: number) => new Date(t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })
export const fmtDay = (t: number) => new Date(t).toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' })
export const fmtDateTime = (iso: string | number | null | undefined) => {
  if (iso == null) return '—'
  const t = typeof iso === 'number' ? iso : Date.parse(iso)
  if (Number.isNaN(t)) return '—'
  return `${new Date(t).toLocaleDateString([], { month: 'short', day: 'numeric' })}, ${fmtTime(t)}`
}

/** Local midnights inside [start, end], for the day separators. */
export function daySeparators(start: number, end: number): number[] {
  const out: number[] = []
  const d = new Date(startOfLocalDay(start))
  if (d.getTime() < start) d.setDate(d.getDate() + 1)
  while (d.getTime() <= end) {
    out.push(d.getTime())
    d.setDate(d.getDate() + 1)
  }
  return out
}

/** Which rows to render: [first, last) with `overscan` extra rows on each side. */
export function visibleRange(scrollTop: number, viewportH: number, rowH: number, total: number, overscan = 6): [number, number] {
  const first = Math.max(0, Math.floor(scrollTop / rowH) - overscan)
  const last = Math.min(total, Math.ceil((scrollTop + viewportH) / rowH) + overscan)
  return [first, Math.max(first, last)]
}

/** Running lanes first (stable), the rest in the server's order. */
export function pinRunning(lanes: DashLane[]): DashLane[] {
  return [...lanes.filter((l) => l.running), ...lanes.filter((l) => !l.running)]
}

export const laneTicket = (l: Pick<DashLane, 'key' | 'repo'>) => l.key.slice(l.repo.length + 1)

export interface DayGroup { day: string; label: string; items: { lane: DashLane; run: DashRun; at: number }[] }
/** Mobile list: every run, newest first, grouped by the local day it started (open runs by `now`). */
export function groupByDay(lanes: DashLane[], now: number): DayGroup[] {
  const all: DayGroup['items'] = []
  for (const lane of lanes) for (const run of lane.runs) all.push({ lane, run, at: runSpan(run, now)[0] })
  all.sort((a, b) => b.at - a.at)
  const groups: DayGroup[] = []
  for (const it of all) {
    const d = startOfLocalDay(it.at)
    const key = String(d)
    let g = groups[groups.length - 1]
    if (!g || g.day !== key) {
      g = { day: key, label: fmtDay(d), items: [] }
      groups.push(g)
    }
    g.items.push(it)
  }
  return groups
}
