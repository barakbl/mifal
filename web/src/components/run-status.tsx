// Shared status visuals for runs and steps (board cards, run view, flow strip).
import { CircleCheckIcon, CircleDashedIcon, CircleSlashIcon, CircleXIcon, ClockIcon, HandIcon, LoaderCircleIcon, PauseCircleIcon } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { RunStatus, StepStatus } from '@/lib/api/types'
import { cn } from '@/lib/utils'

type AnyStatus = RunStatus | StepStatus

interface StatusMeta {
  label: string
  icon: LucideIcon
  /** text colour class */
  text: string
  /** soft background + ring for badges */
  badge: string
  /** solid dot / bar colour */
  solid: string
  spin?: boolean
}

export const STATUS_META: Record<AnyStatus, StatusMeta> = {
  queued: { label: 'Queued', icon: ClockIcon, text: 'text-status-idle', badge: 'bg-status-idle/12 text-status-idle ring-status-idle/25', solid: 'bg-status-idle' },
  pending: { label: 'Pending', icon: CircleDashedIcon, text: 'text-muted-foreground', badge: 'bg-muted text-muted-foreground ring-border', solid: 'bg-muted-foreground/40' },
  running: { label: 'Running', icon: LoaderCircleIcon, text: 'text-status-active-text', badge: 'bg-status-active/12 text-status-active-text ring-status-active/25', solid: 'bg-status-active', spin: true },
  waiting: { label: 'Waiting for you', icon: HandIcon, text: 'text-brand', badge: 'bg-brand/12 text-brand ring-brand/30', solid: 'bg-brand' },
  succeeded: { label: 'Succeeded', icon: CircleCheckIcon, text: 'text-status-ok-text', badge: 'bg-status-ok/12 text-status-ok-text ring-status-ok/25', solid: 'bg-status-ok' },
  failed: { label: 'Failed', icon: CircleXIcon, text: 'text-status-fail-text', badge: 'bg-status-fail/12 text-status-fail-text ring-status-fail/25', solid: 'bg-status-fail' },
  cancelled: { label: 'Cancelled', icon: CircleSlashIcon, text: 'text-muted-foreground', badge: 'bg-muted text-muted-foreground ring-border', solid: 'bg-muted-foreground/60' },
  interrupted: { label: 'Interrupted', icon: PauseCircleIcon, text: 'text-status-warn-text', badge: 'bg-status-warn/12 text-status-warn-text ring-status-warn/25', solid: 'bg-status-warn' },
  skipped: { label: 'Skipped', icon: CircleDashedIcon, text: 'text-muted-foreground', badge: 'bg-muted text-muted-foreground ring-border', solid: 'bg-muted-foreground/30' },
}

export function StatusIcon({ status, className }: { status: AnyStatus; className?: string }) {
  const m = STATUS_META[status]
  const Icon = m.icon
  return (
    <Icon
      aria-hidden
      className={cn('size-4 shrink-0', m.text, m.spin && 'motion-safe:animate-spin', className)}
    />
  )
}

export function StatusBadge({ status, label, className }: { status: AnyStatus; label?: string; className?: string }) {
  const m = STATUS_META[status]
  return (
    <span
      className={cn(
        'inline-flex h-6 items-center gap-1.5 rounded-full px-2 text-xs font-medium ring-1 ring-inset',
        m.badge,
        className,
      )}
    >
      <StatusIcon status={status} className="size-3.5" />
      {label ?? m.label}
    </span>
  )
}

/** Small solid dot; pulses while running. */
export function StatusDot({ status, className }: { status: AnyStatus; className?: string }) {
  const m = STATUS_META[status]
  return (
    <span aria-hidden className={cn('relative inline-flex size-2 shrink-0 rounded-full', m.solid, className)}>
      {m.spin && <span className={cn('absolute inset-0 rounded-full motion-safe:animate-ping opacity-60', m.solid)} />}
    </span>
  )
}
