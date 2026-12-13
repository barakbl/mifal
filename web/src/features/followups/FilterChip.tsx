import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/** The pill toggle of the filter bar and the triage strip, so both look and focus the same. */
export function FilterChip({ pressed, onClick, testId, children, describedBy }: {
  pressed: boolean; onClick: () => void; testId: string; children: ReactNode; describedBy?: string
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      aria-describedby={describedBy}
      data-testid={testId}
      onClick={onClick}
      className={cn(
        'inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-xs transition-colors focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring max-md:h-11 max-md:px-3.5 max-md:text-sm',
        pressed ? 'border-primary bg-primary text-primary-foreground' : 'bg-background hover:bg-muted',
      )}
    >
      {children}
    </button>
  )
}
