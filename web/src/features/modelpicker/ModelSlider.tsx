import { SparklesIcon } from 'lucide-react'
import { useId, useRef, type KeyboardEvent, type PointerEvent } from 'react'
import { Hint } from '@/components/hint'
import { cn } from '@/lib/utils'
import type { Stop } from './lib'

/**
 * A slider over a few named stops (#832): `role=slider` with `aria-valuetext` (the stop's label), arrow / Home / End keys,
 * touch and pointer drag, a tap on the track. The selected stop's label sits above the thumb. `tip` marks the Planner's
 * advice with a small marker below the track; its reason opens on hover, focus or a long press (`Hint`).
 * The track is 44 px tall, so the touch target is big enough at 360 px.
 */
export function ModelSlider({ label, stops, value, onChange, tip = null, disabled = false, testId }: {
  label: string
  stops: Stop[]
  /** the index of the selected stop */
  value: number
  onChange: (index: number) => void
  tip?: { index: number; why: string } | null
  disabled?: boolean
  testId: string
}) {
  const labelId = useId()
  const track = useRef<HTMLDivElement>(null)
  const last = stops.length - 1
  const pct = (i: number) => (last > 0 ? (i / last) * 100 : 0)
  const set = (i: number) => {
    const next = Math.max(0, Math.min(last, i))
    if (next !== value) onChange(next)
  }

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (disabled) return
    const step = e.key === 'ArrowRight' || e.key === 'ArrowUp' || e.key === 'PageUp' ? 1
      : e.key === 'ArrowLeft' || e.key === 'ArrowDown' || e.key === 'PageDown' ? -1 : 0
    if (step !== 0) set(value + step)
    else if (e.key === 'Home') set(0)
    else if (e.key === 'End') set(last)
    else return
    e.preventDefault()
  }

  const fromPointer = (e: PointerEvent<HTMLDivElement>) => {
    const rect = track.current?.getBoundingClientRect()
    if (!rect || rect.width <= 0) return
    set(Math.round(Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)) * last))
  }
  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (disabled) return
    e.currentTarget.setPointerCapture?.(e.pointerId)
    fromPointer(e)
  }
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (!disabled && e.currentTarget.hasPointerCapture?.(e.pointerId)) fromPointer(e)
  }

  return (
    <div className="flex flex-col gap-1" data-testid={testId}>
      <span id={labelId} className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</span>
      <div className={cn('relative', tip ? 'h-[5.75rem]' : 'h-[4.25rem]')}>
        {/* the selected value above the thumb: left-aligned at the first stop, right-aligned at the last (it never leaves the sheet) */}
        <div className="pointer-events-none absolute inset-x-3 top-0 h-6">
          <span
            data-testid={`${testId}-value`}
            aria-hidden
            className="absolute top-0 text-sm font-medium whitespace-nowrap"
            style={{ left: `${pct(value)}%`, transform: `translateX(-${pct(value)}%)` }}
          >
            {stops[value]?.label}
          </span>
        </div>
        <div
          role="slider"
          tabIndex={disabled ? -1 : 0}
          aria-labelledby={labelId}
          aria-orientation="horizontal"
          aria-valuemin={0}
          aria-valuemax={last}
          aria-valuenow={value}
          aria-valuetext={stops[value]?.label}
          aria-disabled={disabled || undefined}
          data-testid={`${testId}-slider`}
          onKeyDown={onKeyDown}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          className={cn(
            'absolute inset-x-0 top-6 h-11 touch-pan-y cursor-pointer rounded-lg outline-none select-none focus-visible:ring-2 focus-visible:ring-ring',
            disabled && 'cursor-not-allowed opacity-60',
          )}
        >
          <div ref={track} className="absolute inset-x-3 top-1/2 h-1.5 -translate-y-1/2 rounded-full bg-muted">
            <div className="absolute inset-y-0 left-0 rounded-full bg-brand/60" style={{ width: `${pct(value)}%` }} />
            {stops.map((s, i) => (
              <span
                key={s.value}
                aria-hidden
                className={cn('absolute top-1/2 size-2 -translate-x-1/2 -translate-y-1/2 rounded-full', i <= value ? 'bg-brand' : 'bg-border')}
                style={{ left: `${pct(i)}%` }}
              />
            ))}
            <span
              aria-hidden
              data-testid={`${testId}-thumb`}
              className="absolute top-1/2 size-6 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-brand bg-background shadow-sm transition-[left]"
              style={{ left: `${pct(value)}%` }}
            />
          </div>
        </div>
        {tip && (
          <div className="absolute inset-x-3 top-[4.25rem] h-6">
            <span className="absolute top-0 -translate-x-1/2" style={{ left: `${pct(tip.index)}%` }}>
              <Hint text={`Planner's tip: ${stops[tip.index]?.label}. ${tip.why}`} side="bottom">
                <span
                  data-testid={`${testId}-tip`}
                  aria-label={`Planner's tip: ${stops[tip.index]?.label}`}
                  className="inline-flex size-6 items-center justify-center rounded-full bg-brand/10 text-brand"
                >
                  <SparklesIcon className="size-3.5" aria-hidden />
                </span>
              </Hint>
            </span>
          </div>
        )}
      </div>
    </div>
  )
}
