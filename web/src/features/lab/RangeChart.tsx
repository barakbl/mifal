import type { LabResult } from '@/lib/api/types'
import { chartCaption, rangeSentences } from './result'

/** The chart covers a fixed -18 to +18 points; a wider value is clamped to the edge (decided in the design review). */
const SPAN = 18
const pos = (fraction: number) => ((Math.max(-SPAN, Math.min(SPAN, fraction * 100)) + SPAN) / (2 * SPAN)) * 100

/**
 * Where the real difference most likely is, on an axis from "A better" to "B better": the zero line, a grey band for what is too small
 * to matter, the range as a bar and the average as a dot. The graphic is hidden from assistive tech; the sentence says the same.
 */
export function RangeChart({ result, minDifference, selfCheck }: { result: LabResult; minDifference: number | null; selfCheck: boolean }) {
  const mean = result.mean_difference
  if (typeof mean !== 'number') return null
  const { lead, rest } = rangeSentences({ self_check: selfCheck ? 'same_against_same' : '' }, result)
  const hasBar = typeof result.low === 'number' && typeof result.high === 'number'
  return (
    <figure data-testid="range-figure" className="m-0 grid gap-2">
      <figcaption>
        <p><b>{lead}</b>{rest ? ` ${rest}` : ''}</p>
      </figcaption>
      <div aria-hidden className="relative mt-2 h-12 border-b border-border" data-testid="range-scale">
        {minDifference != null ? (
          <span data-part="band" className="absolute top-0 bottom-0 bg-muted" style={{ left: `${pos(-minDifference)}%`, width: `${pos(minDifference) - pos(-minDifference)}%` }} />
        ) : null}
        <span data-part="zero" className="absolute top-0 bottom-0 left-1/2 w-px bg-foreground" />
        {hasBar ? (
          <span data-part="bar" className="absolute top-5 h-2 rounded-full" style={{ left: `${pos(result.low as number)}%`, width: `${pos(result.high as number) - pos(result.low as number)}%`, background: 'color-mix(in srgb, var(--primary) 45%, var(--background))' }} />
        ) : null}
        <span data-part="dot" className="absolute top-[18px] -ml-1.5 size-3 rounded-full border-2 border-background bg-primary" style={{ left: `${pos(mean)}%` }} />
      </div>
      <div aria-hidden className="grid grid-cols-[1fr_auto_1fr] text-sm text-muted-foreground">
        <span>A better</span><span>0</span><span className="text-right">B better</span>
      </div>
      <p className="text-sm text-muted-foreground">{chartCaption(minDifference)}</p>
    </figure>
  )
}
