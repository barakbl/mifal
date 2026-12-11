import { CheckIcon, ClockIcon, LogOutIcon, TriangleAlertIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { DailySummary } from '@/lib/api/types'
import { statusBadge, type Tone } from './format'

const TONE: Record<Tone, string> = {
  ok: 'border-border bg-background text-foreground',
  warn: 'border-amber-500/50 bg-amber-500/10 text-amber-800 dark:text-amber-300',
  bad: 'border-destructive/40 bg-destructive/10 text-destructive',
  busy: 'border-primary/40 bg-primary/10 text-primary',
}

export function StatusBadge({ daily, className }: { daily: Pick<DailySummary, 'status' | 'ended_by'>; className?: string }) {
  const { label, tone } = statusBadge(daily)
  const Icon = tone === 'ok' ? CheckIcon : tone === 'bad' ? TriangleAlertIcon : tone === 'busy' ? ClockIcon : LogOutIcon
  return (
    <span className={cn('inline-flex h-6 shrink-0 items-center gap-1 rounded-full border px-2 text-xs font-medium', TONE[tone], className)} data-testid="daily-status">
      <Icon className="size-3" aria-hidden /> {label}
    </span>
  )
}
