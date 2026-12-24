import { cn } from '@/lib/utils'
import type { ChipKind } from './lib'

const KIND: Record<ChipKind, string> = {
  solid: 'border-brand bg-brand text-brand-foreground',
  tint: 'border-brand/50 bg-brand/10 text-brand',
  dashed: 'border-dashed border-muted-foreground/60 text-muted-foreground',
  plain: 'border-border text-foreground',
}

/** The state of an experiment: Waits for you is solid, Running a tinted outline, Draft and On hold dashed, Ended plain (R68). */
export function StateChip({ label, kind, className }: { label: string; kind: ChipKind; className?: string }) {
  return (
    <span data-testid="lab-chip" data-kind={kind} className={cn('inline-flex h-5 shrink-0 items-center rounded-full border px-2 text-xs font-medium whitespace-nowrap', KIND[kind], className)}>
      {label}
    </span>
  )
}
