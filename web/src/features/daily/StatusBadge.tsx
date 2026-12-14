import { CheckIcon, ClockIcon, LogOutIcon, TriangleAlertIcon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { DailySummary } from '@/lib/api/types'
import { statusBadge, type Tone } from './format'

const TONE: Record<Tone, string> = {
  ok: 'border-status-ok/40 bg-status-ok/10 text-status-ok-text',
  warn: 'border-status-warn/50 bg-status-warn/10 text-status-warn-text',
  bad: 'border-status-fail/40 bg-status-fail/10 text-status-fail-text',
  busy: 'border-status-active/40 bg-status-active/10 text-status-active-text',
}

export function StatusBadge({ daily, className }: { daily: Pick<DailySummary, 'status' | 'ended_by'>; className?: string }) {
  const { label, tone } = statusBadge(daily)
  const Icon = tone === 'ok' ? CheckIcon : tone === 'bad' ? TriangleAlertIcon : tone === 'busy' ? ClockIcon : LogOutIcon
  return (
    <Badge variant="outline" className={cn('h-6', TONE[tone], className)} data-testid="daily-status">
      <Icon aria-hidden /> {label}
    </Badge>
  )
}
