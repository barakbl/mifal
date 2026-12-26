import { describe, expect, it } from 'vitest'
import type { DashLane, DashRun } from '@/lib/api/types'
import { makeLane, makeRun, makeShortRunLanes, makeStage } from '../fixtures'
import { HOUR, DAY, MIN_BAR_PX, barRect, laneBars, stageRect, TOUCH_BAR_PX, clampSpan, daySeparators, groupByDay, pinRunning, stepFractions, tickStep, ticks, tOf, viewFromSpan, visibleRange, waitedFractions, xOf, zoomAround, WEEK } from './layout'

const t0 = Date.parse('2026-03-10T00:00:00Z')
const iso = (ms: number) => new Date(ms).toISOString()
const run = (o: Partial<DashRun> = {}): DashRun => ({
  seq: 1, kind: 'issue', feedback_kind: null, status: 'succeeded', created_at: iso(t0), started_at: iso(t0), finished_at: iso(t0 + HOUR),
  duration_ms: HOUR, waited_ms: 0, cost_usd: 1, tokens: { input: 1, output: 1, cache_read: 0, cache_write: 0 }, billing: 'api', error_reason: null, pr: null, steps: [], ...o,
})
const view = viewFromSpan(t0, 10 * HOUR, 1000) // 10 h across 1000 px → 36 s per px

describe('timeline layout', () => {
  it('maps time to x and back', () => {
    expect(xOf(t0, view)).toBe(0)
    expect(xOf(t0 + 5 * HOUR, view)).toBe(500)
    expect(tOf(250, view)).toBe(t0 + 2.5 * HOUR)
  })

  it('a finished bar spans start to finish', () => {
    const b = barRect(run(), t0 + 9 * HOUR, view)
    expect(b).toMatchObject({ x: 0, w: 100, live: false })
  })

  it('a running bar grows to now', () => {
    const r = run({ status: 'running', finished_at: null })
    expect(barRect(r, t0 + 2 * HOUR, view)).toMatchObject({ w: 200, live: true })
    expect(barRect(r, t0 + 4 * HOUR, view).w).toBe(400)
  })

  it('a queued or instant run keeps a minimum width, starting at creation when it never started', () => {
    const q = run({ status: 'queued', started_at: null, finished_at: null, created_at: iso(t0 + HOUR) })
    const b = barRect(q, t0 + HOUR, view)
    expect(b.x).toBe(100)
    expect(b.w).toBe(MIN_BAR_PX)
  })

  it('hatches review steps, else the recorded wait at the end of the bar', () => {
    const withStep = run({ waited_ms: 1, steps: [{ id: 'u', role: null, node_type: 'review', status: 'succeeded', started_at: iso(t0 + HOUR / 4), finished_at: iso(t0 + HOUR / 2) }] })
    expect(waitedFractions(withStep, t0 + 5 * HOUR)).toEqual([{ left: 0.25, width: 0.25 }])
    const noStep = run({ waited_ms: HOUR / 2 })
    expect(waitedFractions(noStep, t0 + 5 * HOUR)).toEqual([{ left: 0.5, width: 0.5 }])
    expect(waitedFractions(run(), t0 + 5 * HOUR)).toEqual([])
    const waiting = run({ status: 'waiting', finished_at: null, waited_ms: 0 })
    expect(waitedFractions(waiting, t0 + HOUR)).toHaveLength(1)
  })

  it('step fractions skip start/end and clip running steps to now', () => {
    const r = run({
      status: 'running', finished_at: null,
      steps: [
        { id: 's', role: null, node_type: 'start', status: 'succeeded', started_at: iso(t0), finished_at: iso(t0) },
        { id: 'a', role: 'planner', node_type: 'agent', status: 'succeeded', started_at: iso(t0), finished_at: iso(t0 + HOUR / 2) },
        { id: 'b', role: 'coder', node_type: 'agent', status: 'running', started_at: iso(t0 + HOUR / 2), finished_at: null },
      ],
    })
    const f = stepFractions(r, t0 + HOUR)
    expect(f.map((x) => x.id)).toEqual(['a', 'b'])
    expect(f[1]).toMatchObject({ left: 0.5, width: 0.5 })
  })

  it('clamps zoom between one hour and a week and keeps the anchor fixed', () => {
    expect(clampSpan(60_000)).toBe(HOUR)
    expect(clampSpan(30 * DAY)).toBe(WEEK)
    expect(clampSpan(30 * DAY, 30 * DAY)).toBe(30 * DAY)
    const z = zoomAround(view, 2, 400, 1000)
    expect(tOf(400, z)).toBeCloseTo(tOf(400, view), 3)
    expect(z.msPerPx).toBeCloseTo(view.msPerPx / 2)
    expect(zoomAround(zoomAround(view, 100, 0, 1000), 100, 0, 1000).msPerPx * 1000).toBe(HOUR)
  })

  it('picks wider tick steps as it zooms out, and ticks stay inside the range', () => {
    expect(tickStep(1000)).toBeLessThan(tickStep(1000 * 600))
    const ts = ticks(t0, t0 + 10 * HOUR, view.msPerPx)
    expect(ts.length).toBeGreaterThan(2)
    expect(ts.every((t) => t.t >= t0 && t.t <= t0 + 10 * HOUR)).toBe(true)
    const days = ticks(t0, t0 + 30 * DAY, (30 * DAY) / 1000)
    expect(days.every((t) => t.major)).toBe(true)
  })

  it('day separators fall on local midnights', () => {
    const seps = daySeparators(t0 - HOUR, t0 + 3 * DAY)
    expect(seps.length).toBeGreaterThanOrEqual(3)
    expect(seps.every((s) => new Date(s).getHours() === 0 && new Date(s).getMinutes() === 0)).toBe(true)
  })

  it('windows rows for virtualization', () => {
    expect(visibleRange(0, 400, 40, 1000)).toEqual([0, 16])
    expect(visibleRange(4000, 400, 40, 1000, 2)).toEqual([98, 112])
    expect(visibleRange(0, 400, 40, 3)).toEqual([0, 3])
  })

  it('pins running lanes first and groups the mobile list by day, newest first', () => {
    const lane = (key: string, runs: DashRun[], running = false): DashLane => ({
      key: `a:${key}`, repo: 'a', repo_name: 'A', workflow: { id: 'default', name: 'Dev', color: 'blue' }, explore: false, issue_number: Number(key), title: key,
      url: null, running, last_activity: iso(t0), runs, stages: [],
    })
    const lanes = [lane('1', [run()]), lane('2', [run({ status: 'running' })], true)]
    expect(pinRunning(lanes).map((l) => l.key)).toEqual(['a:2', 'a:1'])
    const g = groupByDay([lane('1', [run({ seq: 1 }), run({ seq: 2, started_at: iso(t0 + 2 * DAY), finished_at: iso(t0 + 2 * DAY + HOUR) })])], t0 + 3 * DAY)
    expect(g).toHaveLength(2)
    expect(g[0].items[0].run.seq).toBe(2)
  })
})

describe('laneBars', () => {
  const now = Date.parse('2026-12-20T12:00:00Z')
  const width = 800
  const view = viewFromSpan(now - WEEK * 0.97, WEEK, width)
  const all = (b: ReturnType<typeof laneBars>) => [...b.runs, ...b.stages].sort((a, c) => a.x - c.x)
  const noOverlap = (b: ReturnType<typeof laneBars>) => {
    const list = all(b)
    for (let i = 1; i < list.length; i++) expect(list[i].x).toBeGreaterThanOrEqual(list[i - 1].x + list[i - 1].w)
  }

  it('on a touch screen a run shorter than 44 px and the merge after it do not overlap', () => {
    const [lane] = makeShortRunLanes(now)
    const mouse = laneBars(lane, now, view, width, false)
    // the bug: the mouse rectangles widened to the 44 px CSS minimum overlap
    const widened = all(mouse).map((r) => ({ x: r.x, w: Math.max(r.w, TOUCH_BAR_PX) }))
    expect(widened.some((r, i) => i > 0 && r.x < widened[i - 1].x + widened[i - 1].w)).toBe(true)
    const touch = laneBars(lane, now, view, width, true)
    expect(touch.runs.length + touch.stages.length).toBe(4)
    for (const r of all(touch)) expect(r.w).toBeGreaterThanOrEqual(TOUCH_BAR_PX)
    noOverlap(touch)
  })

  it('on a touch screen two merges in a row, a run after a merge and two short runs in a row do not overlap', () => {
    const t = now - 2 * DAY
    const at = (m: number) => new Date(t + m * 60_000).toISOString()
    const run = (seq: number, a: number, b: number) => makeRun({ seq, started_at: at(a), created_at: at(a), finished_at: at(b) })
    const stage = (n: number, a: number, b: number) => makeStage({ n, started_at: at(a), finished_at: at(b) })
    const lane = makeLane({ runs: [run(1, 0, 3), run(2, 5, 8), run(3, 30, 33)], stages: [stage(1, 10, 15), stage(2, 20, 25)] })
    const touch = laneBars(lane, now, view, width, true)
    expect(touch.runs).toHaveLength(3)
    expect(touch.stages).toHaveLength(2)
    for (const r of all(touch)) expect(r.w).toBeGreaterThanOrEqual(TOUCH_BAR_PX)
    noOverlap(touch)
    expect(touch.runs.map((r) => r.run.seq)).toEqual([1, 2, 3])
  })

  it('on a touch screen bars at the right edge stay inside it', () => {
    const lane = makeShortRunLanes(now)[1]
    const touch = laneBars(lane, now, view, width, true)
    expect(touch.runs.length + touch.stages.length).toBe(2)
    for (const r of all(touch)) {
      expect(r.x + r.w).toBeLessThanOrEqual(width)
      expect(r.w).toBeGreaterThanOrEqual(TOUCH_BAR_PX)
    }
    noOverlap(touch)
  })

  it('on a touch screen a long run up to now shrinks to make room for the merge, and keeps its start', () => {
    const t = now - 3 * DAY
    const lane = makeLane({
      runs: [makeRun({ started_at: new Date(t).toISOString(), created_at: new Date(t).toISOString(), finished_at: null, status: 'running' })],
      stages: [makeStage({ started_at: new Date(now - 60_000).toISOString(), finished_at: null, status: 'running' })],
    })
    const mouse = laneBars(lane, now, view, width, false)
    const touch = laneBars(lane, now, view, width, true)
    noOverlap(touch)
    expect(touch.runs[0].x).toBe(mouse.runs[0].x)
    expect(touch.runs[0].w).toBeLessThan(mouse.runs[0].w)
    expect(touch.stages[0].x + touch.stages[0].w).toBeLessThanOrEqual(width)
  })

  it('with a mouse the positions are the time-based rectangles, cut at the left edge', () => {
    const lane = makeShortRunLanes(now)[0]
    const b = laneBars(lane, now, view, width, false)
    expect(b.runs[0].x).toBe(barRect(lane.runs[0], now, view).x)
    expect(b.runs[0].w).toBe(barRect(lane.runs[0], now, view).w)
    expect(b.stages[0].x).toBe(stageRect(lane.stages[0], now, view).x)
    const cut = laneBars(makeLane({ runs: [makeRun({ started_at: new Date(view.start - 3 * HOUR).toISOString(), finished_at: new Date(view.start + 5 * HOUR).toISOString() })] }), now, view, width, false)
    const raw = barRect(cut.runs[0].run, now, view)
    expect(cut.runs[0].x).toBe(-2)
    expect(cut.runs[0].w).toBeCloseTo(raw.w - (-2 - raw.x))
  })

  it('the audit lanes hold the case and none overlap on a touch screen', () => {
    for (const lane of makeShortRunLanes(now)) noOverlap(laneBars(lane, now, view, width, true))
  })
})
