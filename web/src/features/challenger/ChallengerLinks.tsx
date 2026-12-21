import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api, qk } from '@/lib/api/client'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'

const LINK = 'inline-flex min-h-11 items-center rounded-sm text-sm font-medium text-brand underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring sm:min-h-0'

// These links only wire the way to pages other tickets own (the Challenger page, the Daily recap, the Settings
// section, the budget): until a page ships, the router's not-found shows there. Stubs waiting on #1201.
export function OpenBoardLink({ repo, className }: { repo: string; className?: string }) {
  return <Link to={repoPath(repo, '/challenger')} data-action="nav" className={cn(LINK, className)}>Open the board</Link>
}

export function RecapLink({ repo, className }: { repo: string; className?: string }) {
  return <Link to={repoPath(repo, '/daily')} data-action="nav" className={cn(LINK, className)}>Recap</Link>
}

export function CapSettingLink({ repo, className }: { repo: string; className?: string }) {
  return <Link to={`${repoPath(repo, '/settings')}#challenger`} data-action="nav" className={cn(LINK, className)}>The cap is a setting</Link>
}

const usd = (n: number) => `$${Number.isInteger(n) ? n : n.toFixed(2)}`

/** "This week $3 of $20", and at the cap "Paid work stopped" with where to raise it, and when it resets. */
export function BudgetMeter({ repo, className }: { repo: string; className?: string }) {
  const q = useQuery({ queryKey: qk.challengeBudget(repo), queryFn: () => api.getChallengeBudget(repo), staleTime: 30_000, retry: false })
  const b = q.data
  if (!b) return null
  const stopped = b.blocked !== null || b.remaining_usd <= 0
  const resets = new Date(b.resets_at)
  const when = Number.isNaN(resets.getTime()) ? b.resets_at : resets.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
  return (
    <div className={cn('flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground', className)} data-testid="budget-meter-wrap">
      <Link to={repoPath(repo, '/challenger/budget')} id="budget-meter" data-testid="budget-meter" className="inline-flex min-h-11 flex-wrap items-center gap-x-2 gap-y-0.5 rounded-sm outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring sm:min-h-0">
        <span>This week <span className="tabular-nums text-foreground">{usd(b.spent_usd)}</span> of <span className="tabular-nums">{usd(b.cap_usd)}</span></span>
        {stopped && <span className="font-medium text-status-warn-text">Paid work stopped</span>}
        <span>{stopped ? 'Resets' : 'resets'} {when}</span>
      </Link>
      {stopped && <CapSettingLink repo={repo} />}
    </div>
  )
}

/** The links every Challenger surface carries. */
export function ChallengerFooter({ repo, className }: { repo: string; className?: string }) {
  return (
    <div className={cn('flex flex-col gap-1 sm:gap-2', className)} data-testid="challenger-footer">
      <div className="flex flex-wrap items-center gap-x-4"><OpenBoardLink repo={repo} /><RecapLink repo={repo} /></div>
      <BudgetMeter repo={repo} />
    </div>
  )
}
