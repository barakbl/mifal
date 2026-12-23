import { useLayoutEffect, useRef, useState } from 'react'
import type { BrainWeek } from '@/lib/api/types'

const H = 176
const PAD = { l: 30, r: 34, t: 12, b: 26 }
const weekLabel = (iso: string): string => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })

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

/** Notes that entered and left per week as bars, and the number of notes at the end of each week as a line. The table
 *  under it (screen readers only) says the same in words. */
export function BrainChart({ weeks }: { weeks: BrainWeek[] }) {
  const [box, W] = useWidth()
  const inner = W - PAD.l - PAD.r
  const slot = inner / Math.max(1, weeks.length)
  const bar = Math.max(3, Math.min(18, slot / 2.6))
  const top = Math.max(1, ...weeks.flatMap((w) => [w.entered, w.left]))
  const lo = Math.min(...weeks.map((w) => w.notes))
  const hi = Math.max(...weeks.map((w) => w.notes))
  const y = (v: number) => PAD.t + (1 - v / top) * (H - PAD.t - PAD.b)
  const yNotes = (v: number) => PAD.t + (1 - (hi === lo ? 0.5 : (v - lo) / (hi - lo))) * (H - PAD.t - PAD.b) * 0.9 + 4
  const cx = (i: number) => PAD.l + slot * (i + 0.5)
  const line = weeks.map((w, i) => `${i ? 'L' : 'M'}${cx(i).toFixed(1)} ${yNotes(w.notes).toFixed(1)}`).join(' ')
  const every = Math.max(1, Math.ceil(weeks.length / Math.max(2, Math.floor(inner / 64))))
  const summary = `Notes that entered and left the brain each week, and the number of notes at the end of each week: ${weeks.map((w) => `week of ${weekLabel(w.week)}, ${w.entered} in, ${w.left} out, ${w.notes} notes`).join('; ')}.`
  return (
    <div className="flex flex-col gap-1.5" data-testid="brain-chart-box">
      <div ref={box} className="w-full">
        <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="block" role="img" aria-label={summary} data-testid="brain-chart">
          <line x1={PAD.l} x2={W - PAD.r} y1={y(0)} y2={y(0)} className="stroke-border" strokeWidth="1" />
          <text x={PAD.l - 6} y={y(top) + 3} textAnchor="end" className="fill-muted-foreground text-[10px]">{top}</text>
          <text x={PAD.l - 6} y={y(0) + 3} textAnchor="end" className="fill-muted-foreground text-[10px]">0</text>
          {weeks.map((w, i) => (
            <g key={w.week}>
              <rect x={cx(i) - bar - 1} y={y(w.entered)} width={bar} height={Math.max(0, y(0) - y(w.entered))} className="fill-status-ok-text" rx="1.5" data-testid="brain-bar-entered" />
              <rect x={cx(i) + 1} y={y(w.left)} width={bar} height={Math.max(0, y(0) - y(w.left))} className="fill-status-fail-text" rx="1.5" data-testid="brain-bar-left" />
              {i % every === 0 && <text x={cx(i)} y={H - 6} textAnchor="middle" className="fill-muted-foreground text-[10px]">{weekLabel(w.week)}</text>}
            </g>
          ))}
          <path d={line} fill="none" className="stroke-brand" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
          {weeks.map((w, i) => <circle key={w.week} cx={cx(i)} cy={yNotes(w.notes)} r="2.5" className="fill-brand" />)}
          {weeks.length > 0 && <text x={W - PAD.r + 5} y={yNotes(weeks[weeks.length - 1].notes) + 3} className="fill-foreground text-[10px] font-medium">{weeks[weeks.length - 1].notes}</text>}
        </svg>
      </div>
      <p className="flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-muted-foreground" data-testid="brain-legend">
        <span><span aria-hidden className="mr-1 inline-block size-2 rounded-sm bg-status-ok-text align-baseline" />Got in</span>
        <span><span aria-hidden className="mr-1 inline-block size-2 rounded-sm bg-status-fail-text align-baseline" />Left</span>
        <span><span aria-hidden className="mr-1 inline-block h-0.5 w-3 bg-brand align-middle" />Notes at the end of the week</span>
      </p>
      <table className="sr-only" data-testid="brain-chart-table">
        <caption>Notes in the brain per week</caption>
        <thead><tr><th scope="col">Week of</th><th scope="col">Got in</th><th scope="col">Left</th><th scope="col">Notes at the end</th></tr></thead>
        <tbody>
          {weeks.map((w) => <tr key={w.week}><th scope="row">{weekLabel(w.week)}</th><td>{w.entered}</td><td>{w.left}</td><td>{w.notes}</td></tr>)}
        </tbody>
      </table>
    </div>
  )
}
