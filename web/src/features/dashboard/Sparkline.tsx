import { cn } from '@/lib/utils'

/** A tiny line + area chart in plain SVG; `values` are evenly spaced. Decorative: the numbers sit beside it. */
export function Sparkline({ values, className, label }: { values: number[]; className?: string; label?: string }) {
  const W = 100
  const H = 28
  const max = Math.max(...values, 0)
  const n = values.length
  if (n === 0 || max === 0) {
    return (
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className={cn('h-7 w-full text-muted-foreground/40', className)} aria-hidden>
        <line x1="0" x2={W} y1={H - 1} y2={H - 1} stroke="currentColor" strokeWidth="1" strokeDasharray="2 3" vectorEffect="non-scaling-stroke" />
      </svg>
    )
  }
  const x = (i: number) => (n === 1 ? W / 2 : (i / (n - 1)) * W)
  const y = (v: number) => H - 2 - (v / max) * (H - 5)
  const line = values.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(' ')
  const area = `${line} L${x(n - 1).toFixed(1)} ${H} L${x(0).toFixed(1)} ${H} Z`
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className={cn('h-7 w-full text-brand', className)} role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : true}>
      <path d={area} fill="currentColor" opacity="0.12" />
      <path d={line} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
    </svg>
  )
}
