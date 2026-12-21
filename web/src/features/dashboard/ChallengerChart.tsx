import { useLayoutEffect, useRef, useState } from 'react'
import type { ChallengeMarker, ChallengerPoint } from '@/lib/api/types'

const H = 176
const dateLabel = (t: number): string => new Date(t).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const PAD = { l: 34, r: 12, t: 14, b: 28 }

/** The clean pass rate per bucket as a line, with a dashed line and a diamond where a change from a challenge was applied. */
/** The width of the box the chart sits in, so the drawing fills it at its own scale (text stays readable on a phone). */
function useWidth(): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(640)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const read = () => setW(Math.max(260, Math.round(el.clientWidth)) || 640)
    read()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(read)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, w]
}

export function ChallengerChart({ series, markers, from, to }: { series: ChallengerPoint[]; markers: ChallengeMarker[]; from: number; to: number }) {
  const [box, W] = useWidth()
  const points = series
    .filter((p) => p.state === 'ok' && p.clean_pass_rate != null)
    .map((p) => ({ t: new Date(p.start).getTime(), v: (p.clean_pass_rate as number) * 100 }))
  const span = Math.max(1, to - from)
  const x = (t: number) => PAD.l + Math.min(1, Math.max(0, (t - from) / span)) * (W - PAD.l - PAD.r)
  const values = points.map((p) => p.v)
  const lo = Math.max(0, Math.floor((Math.min(...values, 100) - 5) / 10) * 10)
  const hi = Math.min(100, Math.ceil((Math.max(...values, 0) + 5) / 10) * 10)
  const y = (v: number) => PAD.t + (1 - (v - lo) / Math.max(1, hi - lo)) * (H - PAD.t - PAD.b)
  const ticks: number[] = []
  for (let v = lo; v <= hi; v += 10) ticks.push(v)
  const line = points.map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)} ${y(p.v).toFixed(1)}`).join(' ')
  const stamps = points.map((p) => p.t)
  const dates = stamps.length === 0 ? [] : [...new Set([stamps[0], stamps[Math.floor((stamps.length - 1) / 2)], stamps[stamps.length - 1]])].map((t) => ({ t, x: x(t) }))
  const applied = markers.filter((m) => !m.undone).map((m) => ({ m, t: new Date(m.applied_at).getTime() })).filter(({ t }) => t >= from && t <= to)
  return (
    <div ref={box} className="w-full">
    <svg
      viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="block text-brand" role="img" data-testid="challenger-chart"
      aria-label={`Clean pass rate over time${applied.length ? `, ${applied.length} applied ${applied.length === 1 ? 'change' : 'changes'} marked` : ''}`}
    >
      {ticks.map((v) => (
        <g key={v}>
          <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="stroke-border" strokeWidth="1" />
          <text x={PAD.l - 6} y={y(v) + 3} textAnchor="end" className="fill-muted-foreground text-[10px]">{v}%</text>
        </g>
      ))}
      {dates.map((d, i) => (
        <text key={d.t} x={d.x} y={H - 6} textAnchor={dates.length === 1 ? 'middle' : i === 0 ? 'start' : i === dates.length - 1 ? 'end' : 'middle'} className="fill-muted-foreground text-[10px]" data-testid="challenger-date">{dateLabel(d.t)}</text>
      ))}
      {line && <path d={line} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />}
      {points.map((p) => <circle key={p.t} cx={x(p.t)} cy={y(p.v)} r="3" fill="currentColor" />)}
      {applied.map(({ m, t }, i) => (
        <g key={`${m.challenge_id}-${i}`} data-testid="challenger-marker">
          <title>{`ch-${String(m.challenge_id).padStart(4, '0')}: ${m.title}`}</title>
          <line x1={x(t)} x2={x(t)} y1={PAD.t} y2={H - PAD.b} className="stroke-muted-foreground" strokeWidth="1" strokeDasharray="3 3" />
          <path d={`M${x(t)} ${PAD.t - 8} l6 6 -6 6 -6 -6z`} className="fill-foreground" />
        </g>
      ))}
    </svg>
    </div>
  )
}
