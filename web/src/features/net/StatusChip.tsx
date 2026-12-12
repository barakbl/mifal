import { CircleCheckIcon, CircleDashedIcon, TriangleAlertIcon } from 'lucide-react'
import type { SurfaceStatus } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/** Covered, weak and missing each have an icon and a word, never a colour alone. */
export const META: Record<SurfaceStatus, { label: string; icon: typeof CircleCheckIcon; cell: string; chip: string }> = {
  covered: { label: 'Covered', icon: CircleCheckIcon, cell: 'bg-status-ok/15 text-status-ok-text ring-status-ok/30', chip: 'bg-status-ok/10 text-status-ok-text ring-status-ok/25' },
  weak: { label: 'Weak', icon: TriangleAlertIcon, cell: 'bg-status-warn/15 text-status-warn-text ring-status-warn/40', chip: 'bg-status-warn/10 text-status-warn-text ring-status-warn/30' },
  missing: { label: 'Missing', icon: CircleDashedIcon, cell: 'bg-status-fail/8 text-status-fail-text ring-status-fail/25', chip: 'bg-status-fail/8 text-status-fail-text ring-status-fail/25' },
}

export function StatusChip({ status }: { status: SurfaceStatus }) {
  const m = META[status]
  return (
    <span className={cn('inline-flex items-center gap-1 rounded-full px-2 py-px text-xs font-medium ring-1 ring-inset', m.chip)} data-testid={`status-${status}`}>
      <m.icon className="size-3" aria-hidden />{m.label}
    </span>
  )
}
