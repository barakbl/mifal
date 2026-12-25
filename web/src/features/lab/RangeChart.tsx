import type { LabMeasureRef, LabResult } from '@/lib/api/types'
import { chartCaption, measureView, rangeSentences, spanFor } from './result'

/**
 * Where the real difference most likely is, on an axis from "A better" to "B better": the zero line, a grey band for what is too small
 * to matter, the range as a bar and the average as a dot. The graphic is hidden from assistive tech; the sentence says the same.
 * B better is always on the right. A measure where lower is better (#1460) keeps that: its axis runs from +span on the left to
 * \u2212span on the right, so a B with the smaller number sits on the right, and the numbers stay in the measure's own sign and unit.
 */
export function RangeChart({ result, minDifference, selfCheck, measure }: { result: LabResult; minDifference: number | null; selfCheck: boolean; measure?: LabMeasureRef | null }) {
  const mean = result.mean_difference
  if (typeof mean !== 'number') return null
  const m = measureView(measure)
  const { lead, rest } = rangeSentences({ self_check: selfCheck ? 'same_against_same' : '', measure }, result)
  const span = spanFor([mean, result.low, result.high, minDifference], m.fraction)
  const scale = m.fraction ? 100 : 1 // a fraction is shown in points
  const unit = m.fraction ? '' : ` ${m.unit}`
  // Beyond the scale a range or band stops at its end.
  const pos = (value: number) => {
    const x = Math.max(-span, Math.min(span, value * scale))
    return (((m.lower ? -x : x) + span) / (2 * span)) * 100
  }
  const near = (a: number, b: number) => Math.min(pos(a), pos(b))
  const wide = (a: number, b: number) => Math.abs(pos(a) - pos(b))
  const hasBar = typeof result.low === 'number' && typeof result.high === 'number'
  return (
    <figure data-testid="range-figure" className="m-0 grid gap-2">
      <figcaption>
        <p><b>{lead}</b>{rest ? ` ${rest}` : ''}</p>
      </figcaption>
      <div aria-hidden className="mt-2 h-12 border-b border-border px-1.5" data-testid="range-scale">
        <div className="relative h-full" data-part="track">
          {minDifference != null ? (
            <span data-part="band" className="absolute top-0 bottom-0 bg-muted" style={{ left: `${near(-minDifference, minDifference)}%`, width: `${wide(-minDifference, minDifference)}%` }} />
          ) : null}
          <span data-part="zero" className="absolute top-0 bottom-0 left-1/2 w-px bg-foreground" />
          {hasBar ? (
            <span data-part="bar" className="absolute top-5 h-2 rounded-full" style={{ left: `${near(result.low as number, result.high as number)}%`, width: `${wide(result.low as number, result.high as number)}%`, background: 'color-mix(in srgb, var(--primary) 45%, var(--background))' }} />
          ) : null}
          <span data-part="dot" className="absolute top-[18px] -ml-1.5 size-3 rounded-full border-2 border-background bg-primary" style={{ left: `${pos(mean)}%` }} />
        </div>
      </div>
      <div aria-hidden className="grid grid-cols-[1fr_auto_1fr] text-sm text-muted-foreground">
        <span className="flex gap-2"><span data-part="min" className="tabular-nums">{m.lower ? `+${span}${unit}` : `\u2212${span}${unit}`}</span><span>A better</span></span>
        <span data-part="zero-label">0</span>
        <span className="flex justify-end gap-2"><span>B better</span><span data-part="max" className="tabular-nums">{m.lower ? `\u2212${span}${unit}` : `+${span}${unit}`}</span></span>
      </div>
      <p className="text-sm text-muted-foreground">{chartCaption(minDifference, measure)}</p>
    </figure>
  )
}
