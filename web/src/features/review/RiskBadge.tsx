import { ShieldAlertIcon, ShieldCheckIcon, ShieldIcon } from 'lucide-react'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { EffectiveRisk, Risk, RiskLevel } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { RISK_LABEL, RISK_STYLE } from './lib'

const ICON: Record<RiskLevel, typeof ShieldIcon> = { low: ShieldCheckIcon, medium: ShieldIcon, high: ShieldAlertIcon }

/** Compact planner risk badge (low green / medium amber / high red); the tooltip carries the planner's note. */
export function RiskBadge({ risk: planner, effective, className, testId }: { risk: Risk; effective?: EffectiveRisk | null; className?: string; testId?: string }) {
  // the effective level (the stricter of the Planner's and the diff's) with its reason replaces the Planner's note
  const observe = effective?.mode === 'observe' ? ' Observe: the merge rules still use the Planner’s level.' : ''
  const risk: Risk = effective ? { level: effective.level, note: `${effective.reason}${observe}` } : planner
  const Icon = ICON[risk.level]
  const badge = (
    <span
      tabIndex={-1}
      data-testid={testId ?? 'risk-badge'}
      data-risk={risk.level}
      aria-label={`${RISK_LABEL[risk.level]}${risk.note ? `: ${risk.note}` : ''}`}
      className={cn('inline-flex h-[18px] items-center gap-1 rounded-full px-1.5 text-[11px] font-medium capitalize ring-1 ring-inset', RISK_STYLE[risk.level].badge, className)}
    >
      <Icon className="size-3" aria-hidden />
      {risk.level}
    </span>
  )
  if (!risk.note) return badge
  return (
    <Tooltip>
      <TooltipTrigger render={badge} />
      <TooltipContent className="max-w-64 text-balance">{RISK_LABEL[risk.level]}: {risk.note}</TooltipContent>
    </Tooltip>
  )
}
