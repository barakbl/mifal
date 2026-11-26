import { useState } from 'react'
import { useIsMobile } from '@/hooks/use-mobile'
import type { DashDay } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { barFraction, dayLabel, dayRuns, dayValue, niceMax, ticks, type DayMetric } from './lib/series'
import { PanelEmpty, PanelShell, SegToggle } from './PanelShell'

const OUTCOMES = [
  { key: 'succeeded', label: 'Succeeded', cls: 'bg-status-ok', pattern: undefined },
  { key: 'failed', label: 'Failed', cls: 'bg-status-fail', pattern: 'repeating-linear-gradient(45deg, rgb(255 255 255 / .45) 0 2px, transparent 2px 5px)' },
  { key: 'cancelled', label: 'Cancelled', cls: 'bg-muted-foreground/50', pattern: 'radial-gradient(rgb(255 255 255 / .6) 1px, transparent 1.2px)' },
  { key: 'other', label: 'Still running', cls: 'bg-status-active', pattern: 'repeating-linear-gradient(0deg, rgb(255 255 255 / .45) 0 2px, transparent 2px 5px)' },
] as const

/** The exact numbers of a day, as one sentence (the bar's accessible name and its tooltip). */
export function dayDescription(d: DashDay): string {
  const n = dayRuns(d)
  return `${dayLabel(d.date)}: ${n} ${n === 1 ? 'run' : 'runs'} (${d.succeeded} succeeded, ${d.failed} failed, ${d.cancelled} cancelled, ${d.other} still running), ${formatCost(d.cost_usd)}`
}

export function ActivityPanel({ series, onZoomDay }: { series: DashDay[]; onZoomDay: (date: string) => void }) {
  const [metric, setMetric] = useState<DayMetric>('runs')
  const [active, setActive] = useState<string | null>(null)
  const empty = series.length === 0 || series.every((d) => dayRuns(d) === 0 && d.cost_usd === 0)
  const mobile = useIsMobile()
  const peak = Math.max(0, ...series.map((d) => dayValue(d, metric)))
  // run counts are whole numbers: a multiple of 4 keeps every gridline on an integer
  const top = metric === 'runs' ? Math.max(4, Math.ceil(peak / 4) * 4) : niceMax(peak)
  const fmt = (v: number) => (metric === 'cost' ? formatCost(v) : String(Math.round(v)))
  const step = Math.max(1, Math.ceil(series.length / (mobile ? 3 : 8)))
  const hovered = series.find((d) => d.date === active) ?? null

  return (
    <PanelShell
      testid="activity-panel"
      title="Activity by day"
      hint="Local days. Click a day to zoom the timeline to it."
      className="md:col-span-2 xl:col-span-3"
      action={<SegToggle label="Show" testid="activity-toggle" value={metric} onChange={setMetric} options={[{ value: 'runs', label: 'Runs' }, { value: 'cost', label: 'Cost' }]} />}
    >
      {empty ? (
        <PanelEmpty testid="activity-empty">No runs on any day in this window.</PanelEmpty>
      ) : (
        <>
          <div className="flex gap-2">
            <div aria-hidden className="relative h-44 w-12 shrink-0 text-right text-[11px] tabular-nums text-muted-foreground">
              {ticks(top).map((v, i) => (
                <span key={i} className="absolute right-0 -translate-y-1/2 leading-none" style={{ bottom: `${(i / 4) * 100}%` }}>{fmt(v)}</span>
              ))}
            </div>
            <div className="relative h-44 min-w-0 flex-1">
              {ticks(top).map((_, i) => (
                <div key={i} aria-hidden className={cn('absolute inset-x-0 border-t', i === 0 ? 'border-border' : 'border-dashed border-border/60')} style={{ bottom: `${(i / 4) * 100}%` }} />
              ))}
              <div className="absolute inset-0 flex items-end gap-px sm:gap-0.5">
                {series.map((d) => {
                  const frac = barFraction(dayValue(d, metric), top)
                  const total = dayRuns(d)
                  return (
                    <button
                      key={d.date}
                      type="button"
                      data-testid="day-bar"
                      data-date={d.date}
                      aria-label={dayDescription(d)}
                      onClick={() => onZoomDay(d.date)}
                      onMouseEnter={() => setActive(d.date)}
                      onMouseLeave={() => setActive((a) => (a === d.date ? null : a))}
                      onFocus={() => setActive(d.date)}
                      onBlur={() => setActive((a) => (a === d.date ? null : a))}
                      className={cn('group relative flex h-full min-w-0 flex-1 cursor-pointer items-end rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring', active === d.date && 'bg-muted/60')}
                    >
                      <span className="flex w-full flex-col-reverse overflow-hidden rounded-t-[3px]" style={{ height: `${frac * 100}%`, minHeight: frac > 0 ? 2 : 0 }}>
                        {metric === 'cost' ? (
                          <span className="block w-full flex-1 bg-brand" />
                        ) : (
                          OUTCOMES.map((o) => {
                            const v = d[o.key]
                            return v > 0 ? (
                              <span key={o.key} data-outcome={o.key} className={cn('block w-full border-t border-card first:border-t-0', o.cls)} style={{ flexGrow: v, backgroundImage: o.pattern, backgroundSize: o.key === 'cancelled' ? '5px 5px' : undefined }} />
                            ) : null
                          })
                        )}
                      </span>
                      {total === 0 && metric === 'runs' && <span aria-hidden className="absolute inset-x-0 bottom-0 h-px bg-border" />}
                    </button>
                  )
                })}
              </div>
              {hovered && (
                <div
                  role="status"
                  data-testid="day-tooltip"
                  className="pointer-events-none absolute top-0 z-10 w-max max-w-56 -translate-x-1/2 rounded-lg border bg-popover px-2.5 py-1.5 text-xs tabular-nums shadow-md"
                  style={{ left: `clamp(7rem, ${((series.indexOf(hovered) + 0.5) / series.length) * 100}%, calc(100% - 7rem))` }}
                >
                  <div className="font-medium">{dayLabel(hovered.date)}</div>
                  {OUTCOMES.map((o) => (
                    <div key={o.key} className="flex items-center justify-between gap-4">
                      <span className="inline-flex items-center gap-1.5 text-muted-foreground"><span aria-hidden className={cn('size-2 rounded-sm', o.cls)} />{o.label}</span>
                      <span>{hovered[o.key]}</span>
                    </div>
                  ))}
                  <div className="mt-0.5 flex justify-between gap-4 border-t pt-0.5"><span className="text-muted-foreground">Cost</span><span>{formatCost(hovered.cost_usd)}</span></div>
                </div>
              )}
            </div>
          </div>
          <div aria-hidden className="mt-1.5 flex gap-2">
            <div className="w-12 shrink-0" />
            <div className="flex min-w-0 flex-1 gap-px sm:gap-0.5">
              {series.map((d, i) => (
                <div key={d.date} className="relative h-4 min-w-0 flex-1">
                  {i % step === 0 && <span className="absolute left-1/2 -translate-x-1/2 whitespace-nowrap text-[11px] tabular-nums text-muted-foreground">{dayLabel(d.date)}</span>}
                </div>
              ))}
            </div>
          </div>
          {metric === 'runs' && (
            <ul aria-label="Legend" className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
              {OUTCOMES.map((o) => (
                <li key={o.key} className="inline-flex items-center gap-1.5">
                  <span aria-hidden className={cn('size-3 rounded-sm', o.cls)} style={{ backgroundImage: o.pattern, backgroundSize: o.key === 'cancelled' ? '5px 5px' : undefined }} />
                  {o.label}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </PanelShell>
  )
}
