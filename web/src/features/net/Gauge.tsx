import type { GaugeName } from '@/lib/api/types'
import { cn } from '@/lib/utils'

export const GAUGE_LABEL: Record<GaugeName, string> = { surface: 'Surface coverage', reach: 'Code reach', mutation: 'Mutation score' }
export const GAUGE_NAMES: GaugeName[] = ['surface', 'reach', 'mutation']

const R = 40
const point = (pct: number, radius: number) => {
  const a = Math.PI * (1 - pct / 100)
  return { x: 50 + radius * Math.cos(a), y: 50 - radius * Math.sin(a) }
}

export const pct = (v: number | null | undefined) => (v == null ? '—' : `${Number(v.toFixed(1))}%`)
export const signed = (v: number | null | undefined) => (v == null ? '' : `${v > 0 ? '+' : ''}${Number(v.toFixed(1))}`)

/** One gauge as a half ring with a tick at the target; a gauge that cannot be measured says why instead of showing 0. */
export function Gauge({ name, value, target, delta, unavailable, label, hint }: {
  name: GaugeName; value: number | null; target: number; delta?: number | null; unavailable?: string
  /** the gauge's name in plain words (the gauges page shows it to people outside the team) */
  label?: string; hint?: string
}) {
  const title = label ?? GAUGE_LABEL[name]
  const met = value != null && value >= target
  const tick = [point(target, R - 7), point(target, R + 6)]
  const shown = value == null ? 0 : Math.max(0, Math.min(100, value))
  return (
    <div className="flex flex-col items-center rounded-2xl border bg-card p-4" data-testid={`gauge-${name}`} data-available={value != null}>
      <h3 className="text-sm font-medium">{title}</h3>
      {hint && <p className="mt-0.5 text-center text-xs text-muted-foreground">{hint}</p>}
      <div className="relative mt-2 w-full max-w-44">
        <svg viewBox="0 0 100 58" className="w-full" role="img" aria-label={value == null ? `${title}: not available${unavailable ? `. ${unavailable}` : ''}` : `${title}: ${pct(value)}, target ${target}%${delta ? `, ${signed(delta)} points since the last round` : ''}`}>
          <path d="M10 50 A40 40 0 0 1 90 50" pathLength={100} fill="none" strokeWidth={9} strokeLinecap="round" className="stroke-muted" />
          {value != null && shown > 0 && (
            <path d="M10 50 A40 40 0 0 1 90 50" pathLength={100} fill="none" strokeWidth={9} strokeLinecap="round" strokeDasharray={`${shown} 100`}
              className={met ? 'stroke-status-ok' : 'stroke-status-active'} />
          )}
          <line x1={tick[0].x} y1={tick[0].y} x2={tick[1].x} y2={tick[1].y} strokeWidth={2} className="stroke-foreground" data-testid={`gauge-${name}-target`} />
        </svg>
        <div className="absolute inset-x-0 bottom-0 text-center text-2xl leading-none font-semibold tabular-nums" data-testid={`gauge-${name}-value`}>{pct(value)}</div>
      </div>
      <p className="mt-2 flex flex-wrap items-center justify-center gap-x-2 text-xs text-muted-foreground">
        <span>target {target}%</span>
        {met && <span className="font-medium text-status-ok-text">met</span>}
        {delta != null && delta !== 0 && (
          <span data-testid={`gauge-${name}-delta`} className={cn('rounded-full px-1.5 py-px font-medium ring-1 ring-inset', delta > 0 ? 'bg-status-ok/10 text-status-ok-text ring-status-ok/25' : 'bg-status-fail/8 text-status-fail-text ring-status-fail/25')}>
            {signed(delta)} last round
          </span>
        )}
      </p>
      {value == null && <p className="mt-1 text-center text-xs text-muted-foreground" data-testid={`gauge-${name}-why`}>Not available: {unavailable || 'not measured yet'}</p>}
    </div>
  )
}

/** A thin gauge for the board card. */
export function MiniGauge({ name, value, target }: { name: GaugeName; value: number | null; target: number }) {
  const met = value != null && value >= target
  return (
    <div className="grid gap-0.5" data-testid={`mini-${name}`}>
      <div className="flex justify-between gap-2 text-xs"><span className="truncate text-muted-foreground">{GAUGE_LABEL[name]}</span><span className="font-medium tabular-nums">{pct(value)}</span></div>
      <div className="relative h-1.5 rounded-full bg-muted" role="img" aria-label={`${GAUGE_LABEL[name]} ${pct(value)}, target ${target}%`}>
        {value != null && <div className={cn('h-full rounded-full', met ? 'bg-status-ok' : 'bg-status-active')} style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />}
        <span className="absolute top-[-2px] h-2.5 w-px bg-foreground" style={{ left: `${target}%` }} aria-hidden />
      </div>
    </div>
  )
}
