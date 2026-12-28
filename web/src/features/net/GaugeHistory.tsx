import type { GaugeName, NetRound } from '@/lib/api/types'
import { GAUGE_NAMES, pct } from './Gauge'

const W = 120
const H = 36

/** One small line per gauge over all the rounds. Each line is an image with a text alternative that lists every value. */
export function GaugeHistory({ rounds, labels }: { rounds: NetRound[]; labels: Record<GaugeName, string> }) {
  if (rounds.length === 0) return null
  const x = (i: number) => (rounds.length === 1 ? W / 2 : 4 + (i * (W - 8)) / (rounds.length - 1))
  const y = (v: number) => H - 4 - (Math.max(0, Math.min(100, v)) * (H - 8)) / 100
  return (
    <section aria-labelledby="gauge-history-title" className="rounded-2xl border bg-card p-4 sm:p-5" data-testid="gauge-history">
      <h2 id="gauge-history-title" className="mb-3 text-sm font-semibold">Over all rounds</h2>
      <ul className="grid gap-3 sm:grid-cols-3">
        {GAUGE_NAMES.map((g) => {
          const values = rounds.map((r) => r.gauges[g])
          const segments: string[][] = [[]]
          values.forEach((v, i) => {
            if (v == null) segments.push([])
            else segments[segments.length - 1].push(`${x(i).toFixed(1)},${y(v).toFixed(1)}`)
          })
          const said = values.map((v, i) => `round ${rounds[i].n}: ${pct(v)}`).join(', ')
          return (
            <li key={g} className="min-w-0" data-testid={`history-${g}`}>
              <p className="text-xs text-muted-foreground">{labels[g]}</p>
              <svg viewBox={`0 0 ${W} ${H}`} className="mt-1 h-10 w-full" role="img" aria-label={`${labels[g]} over ${rounds.length} round${rounds.length === 1 ? '' : 's'}: ${said}`}>
                <line x1={0} x2={W} y1={H - 4} y2={H - 4} className="stroke-border" strokeWidth={1} />
                {segments.filter((s) => s.length > 1).map((s, i) => <polyline key={i} points={s.join(' ')} fill="none" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" className="stroke-status-active" />)}
                {values.map((v, i) => v != null && <circle key={i} cx={x(i)} cy={y(v)} r={2.5} className="fill-status-active" />)}
              </svg>
              <p className="text-xs tabular-nums text-muted-foreground" aria-hidden>{pct(values.find((v) => v != null) ?? null)} → {pct([...values].reverse().find((v) => v != null) ?? null)}</p>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
