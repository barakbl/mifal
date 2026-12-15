import { CheckIcon } from 'lucide-react'
import type { HealthKey } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/** The small icon of a health flag, shared by the strip and the boxes. Colours are tokens in map.css (light and dark). */
export function HealthMark({ k, className }: { k: HealthKey; className?: string }) {
  const base = 'inline-block size-2.5 shrink-0'
  switch (k) {
    case 'stale': return <span aria-hidden className={cn(base, 'rounded-full bg-[var(--map-warn)]', className)} />
    case 'broken': return <span aria-hidden className={cn(base, 'rounded-full bg-[var(--map-bad)]', className)} />
    case 'pending': return <span aria-hidden className={cn(base, 'rounded-[3px] border-[1.5px] border-dashed border-foreground/70', className)} />
    case 'never': return <span aria-hidden className={cn(base, 'rounded-full border-[1.5px] border-muted-foreground opacity-70', className)} />
    case 'new': return <span aria-hidden className={cn('inline-flex h-3 shrink-0 items-center rounded-full bg-primary px-1 text-[8px] font-bold leading-none text-primary-foreground', className)}>N</span>
  }
}

export const OkMark = () => <CheckIcon aria-hidden className="size-3.5" />
