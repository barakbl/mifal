import { describe, expect, it } from 'vitest'
import type { DashLane, DashRun } from '@/lib/api/types'
import { HOUR, DAY, MIN_BAR_PX, barRect, clampSpan, daySeparators, groupByDay, pinRunning, stepFractions, tickStep, ticks, tOf, viewFromSpan, visibleRange, waitedFractions, xOf, zoomAround, WEEK } from './layout'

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
