import { useRef } from 'react'
import { cn } from '@/lib/utils'

export interface SegmentOption<T extends string> { value: T; label: string; hint?: string }

/** A small radio-group segmented control (roving tabindex, arrow keys). */
export function Segmented<T extends string>({ value, onChange, options, label, disabled, testId, className }: {
  value: T
  onChange: (v: T) => void
  options: SegmentOption<T>[]
  label: string
  disabled?: boolean
  testId?: string
  className?: string
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const idx = Math.max(0, options.findIndex((o) => o.value === value))
  const move = (to: number) => {
    const n = (to + options.length) % options.length
    onChange(options[n].value)
    refs.current[n]?.focus()
  }
  return (
    <div
      role="radiogroup"
      aria-label={label}
      data-testid={testId}
      className={cn('inline-flex w-full rounded-lg bg-muted p-[3px] sm:w-fit', disabled && 'opacity-60', className)}
    >
      {options.map((o, i) => {
        const on = o.value === value
        return (
          <button
            key={o.value}
            ref={(el) => { refs.current[i] = el }}
            type="button"
            role="radio"
            aria-checked={on}
            disabled={disabled}
            tabIndex={i === idx ? 0 : -1}
            data-testid={testId ? `${testId}-${o.value}` : undefined}
            onClick={() => !on && onChange(o.value)}
            onKeyDown={(e) => {
              if (e.key === 'ArrowRight' || e.key === 'ArrowDown') { e.preventDefault(); move(i + 1) }
              else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') { e.preventDefault(); move(i - 1) }
            }}
            className={cn(
              'inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-md border border-transparent px-2.5 text-[13px] font-medium outline-none transition-all focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-7 sm:flex-none',
              on ? 'bg-background text-foreground shadow-sm dark:border-input dark:bg-input/30' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {o.label}
            {o.hint && <span className={cn('text-[11px] font-normal', on ? 'text-muted-foreground' : 'text-muted-foreground/80')}>· {o.hint}</span>}
          </button>
        )
      })}
    </div>
  )
}
