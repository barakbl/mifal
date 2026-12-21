import { Link } from 'react-router'
import type { ChallengeBudget } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { dayLabel, meterLevel, usd, type MeterLevel } from './lib'

export const PAID_STOPS = 'At the cap paid work stops until next week; free work goes on.'

const BAR: Record<MeterLevel, string> = { under: 'bg-primary', near: 'bg-amber-500', at: 'bg-destructive' }
const NOTE: Record<MeterLevel, (b: ChallengeBudget) => string> = {
  under: (b) => `${usd(Math.max(0, b.remaining_usd))} left`,
  near: (b) => `${usd(Math.max(0, b.remaining_usd))} left · near the cap`,
  at: () => 'Paid work stopped',
}

/** This week's spend against the cap: three states (under, near, at), and what the cap means. Links to the Budget page. */
export function BudgetMeter({ repo, budget }: { repo: string; budget: ChallengeBudget }) {
  const level = meterLevel(budget)
  const pct = budget.cap_usd > 0 ? Math.min(100, (budget.spent_usd / budget.cap_usd) * 100) : 100
  return (
    <Link
      to={repoPath(repo, '/challenger/budget')}
      data-testid="budget-meter"
      data-level={level}
      aria-label={`Weekly budget: ${usd(budget.spent_usd)} of ${usd(budget.cap_usd)}. Open the budget.`}
      className="grid min-w-0 gap-1.5 rounded-xl border bg-card px-3.5 py-3 text-sm shadow-[var(--shadow-card)] outline-none transition-colors hover:bg-muted/40 focus-visible:ring-3 focus-visible:ring-ring/50 md:w-80"
    >
      <span className="flex items-baseline justify-between gap-2">
        <span className="text-muted-foreground">This week</span>
        <span className="tabular-nums"><b>{usd(budget.spent_usd)}</b> <span className="text-muted-foreground">of {usd(budget.cap_usd)}</span></span>
      </span>
      <span className="block h-2 overflow-hidden rounded-full bg-muted" role="presentation">
        <i className={cn('block h-full rounded-full not-italic', BAR[level])} style={{ width: `${pct}%` }} />
      </span>
      <span className="flex items-baseline justify-between gap-2 text-xs text-muted-foreground">
        <span data-testid="meter-note" className={cn(level === 'at' && 'font-medium text-destructive')}>{NOTE[level](budget)}</span>
        <span>Resets {dayLabel(budget.resets_at)}</span>
      </span>
      <span className="text-xs text-muted-foreground" data-testid="meter-rule">{PAID_STOPS}</span>
    </Link>
  )
}
