import { CircleDollarSignIcon, InfoIcon, TriangleAlertIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import type { ChallengeBudget } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { dayLabel, usd } from './lib'

export function Banner({ tone, icon, testId, children }: { tone: 'info' | 'warn'; icon: ReactNode; testId: string; children: ReactNode }) {
  return (
    <div
      role={tone === 'warn' ? 'alert' : 'status'}
      data-testid={testId}
      className={cn('flex gap-2.5 rounded-xl border px-3.5 py-3 text-sm', tone === 'warn' ? 'border-amber-500/40 bg-amber-500/10' : 'bg-muted/40')}
    >
      <span className="mt-0.5 shrink-0 [&>svg]:size-4" aria-hidden>{icon}</span>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  )
}

/** The cap is reached: paid work stopped, free work goes on. The reason and next step come from the server. */
export function CapBanner({ budget, settingsTo }: { budget: ChallengeBudget; settingsTo: string }) {
  if (!budget.blocked) return null
  return (
    <Banner tone="warn" icon={<CircleDollarSignIcon />} testId="cap-banner">
      <strong>At the weekly cap of {usd(budget.cap_usd)}.</strong> Paid work (looks, writing fact checks, note rewrites) stopped until {dayLabel(budget.resets_at)}.
      Free work goes on: scorecards, fact check runs and Undo.{' '}
      <Link to={settingsTo} className="underline underline-offset-2">The cap is a setting</Link>; the Challenger never changes it.
      <span className="mt-1 block text-xs text-muted-foreground" data-testid="cap-message">{budget.blocked.message}</span>
    </Banner>
  )
}

/** The code dropped challenges whose evidence points at runs, steps or notes that do not exist. */
export function DroppedBanner({ count }: { count: number }) {
  if (count <= 0) return null
  return (
    <Banner tone="info" icon={<InfoIcon />} testId="dropped-banner">
      <strong>{count} {count === 1 ? 'challenge' : 'challenges'} dropped</strong>: their evidence pointed at runs, steps or notes that do not exist.
      Code checks every link before a card is made.
    </Banner>
  )
}

/** A look that failed: nothing changed. Shown when the newest saved look (`GET /challenges/last-look`) has the outcome `failed`. */
export function LookFailedBanner({ reason, spent }: { reason: string; spent: number | null }) {
  return (
    <Banner tone="warn" icon={<TriangleAlertIcon />} testId="look-failed-banner">
      <strong>The look failed.</strong> {reason}{spent != null ? ` ${usd(spent)} spent.` : ''} Nothing changed. A new look is queued after the next run ends.
    </Banner>
  )
}
