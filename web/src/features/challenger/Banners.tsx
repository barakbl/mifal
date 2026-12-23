import { CircleDollarSignIcon, InfoIcon, TriangleAlertIcon } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import type { ChallengeBudget, ChallengeDropped } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { ChallengerMark } from './ChallengerMark'
import { dayLabel, usd } from './lib'

export function Banner({ tone, icon, testId, children }: { tone: 'info' | 'warn' | 'danger'; icon: ReactNode; testId: string; children: ReactNode }) {
  return (
    <div
      role={tone === 'info' ? 'status' : 'alert'}
      data-testid={testId}
      className={cn('flex gap-2.5 rounded-xl border px-3.5 py-3 text-sm', tone === 'warn' && 'border-amber-500/40 bg-amber-500/10', tone === 'danger' && 'border-red-300 bg-red-50 dark:border-red-500/40 dark:bg-red-500/10', tone === 'info' && 'bg-muted/40')}
    >
      <span className={cn('mt-0.5 shrink-0 [&>svg]:size-4', tone === 'danger' && 'text-destructive')} aria-hidden>{icon}</span>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  )
}

/** The cap is reached: paid work stopped, free work goes on. The reason and next step come from the server. */
export function CapBanner({ budget, settingsTo }: { budget: ChallengeBudget; settingsTo: string }) {
  if (!budget.blocked) return null
  return (
    <Banner tone="danger" icon={<CircleDollarSignIcon />} testId="cap-banner">
      <strong>At the cap: {usd(budget.spent_usd)} of {usd(budget.cap_usd)}.</strong> Paid work stopped until {dayLabel(budget.resets_at)}. Free work goes on.{' '}
      A look costs at most $1, so the cap is never passed by more than the look in progress, which stops.{' '}
      <Link to={settingsTo} className="underline underline-offset-2">The cap is a setting</Link>; the Challenger never changes it.
      <span className="mt-1 block text-xs text-muted-foreground" data-testid="cap-message">{budget.blocked.message}</span>
    </Banner>
  )
}

/**
 * The code dropped challenges whose evidence points at runs, steps or notes that do not exist (#1312 D25): this week's count,
 * which resets on Monday, and "Show the 3" with each title and why it was dropped.
 */
export function DroppedBanner({ dropped }: { dropped: ChallengeDropped | undefined }) {
  const [open, setOpen] = useState(false)
  const count = dropped?.dropped ?? 0
  if (count <= 0) return null
  const items = dropped?.items ?? []
  return (
    <Banner tone="info" icon={<InfoIcon />} testId="dropped-banner">
      <strong>{count} {count === 1 ? 'challenge' : 'challenges'} dropped this week</strong>: their evidence pointed at runs, steps or notes that do not exist.
      Code checks every link before a card is made.
      {items.length > 0 && (
        <>
          {' '}<button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} data-testid="dropped-show" className="inline-flex min-h-11 items-center font-medium underline underline-offset-2 sm:min-h-0">{open ? 'Hide' : `Show the ${count}`}</button>
          {open && (
            <ul className="mt-2 grid gap-1.5" data-testid="dropped-list">
              {items.map((d, i) => <li key={`${d.at}-${i}`}><span className="font-medium">{d.title}</span> <span className="text-muted-foreground">· {d.reason}</span></li>)}
            </ul>
          )}
        </>
      )}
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

/** The Challenger was just turned on and has no cards yet (#1312 D6). */
export function IsOnBanner() {
  return (
    <Banner tone="info" icon={<ChallengerMark />} testId="challenger-on-banner">
      <strong>The Challenger is on.</strong> It looks at each run after it ends and turns doubts into challenges here. It never touches a run in flight.
    </Banner>
  )
}

/** A card the owner just made with "Challenge this…" (#1312 D24): said on the board, and the card is outlined. */
export function MadeBanner({ id, onOpen }: { id: string; onOpen: () => void }) {
  return (
    <Banner tone="info" icon={<ChallengerMark />} testId="made-banner">
      <strong>Card {id} made.</strong> It is outlined on the board.{' '}
      <button type="button" onClick={onOpen} className="inline-flex min-h-11 items-center font-medium underline underline-offset-2 sm:min-h-0">Open it</button>
    </Banner>
  )
}
