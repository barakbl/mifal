import type { ReactNode } from 'react'
import { useChallengeBudget } from './hooks'
import { BudgetMeter } from './BudgetMeter'
import { MarkTile } from './ChallengerMark'
import { ChallengerTabs } from './ChallengerTabs'

/**
 * The one header of Board, Rulings and Budget (#1312 D2): the sign on its tile, "Challenger", the sentence with the repo's
 * name (a phone hides it), the meter at the right and the underlined tabs. The pages add nothing of their own above the tabs.
 */
export function ChallengerHeader({ repo, current, enabled = true, children }: { repo: string; current: 'board' | 'rulings' | 'budget'; enabled?: boolean; children?: ReactNode }) {
  const budget = useChallengeBudget(repo, enabled)
  return (
    <header className="mb-5 grid gap-4" data-testid="challenger-header">
      <div className="flex items-start justify-between gap-4 max-md:flex-col">
        <div className="flex min-w-0 items-center gap-3">
          <MarkTile />
          <div className="min-w-0">
            <h1 className="text-xl font-semibold tracking-tight">Challenger</h1>
            <p className="text-sm text-muted-foreground max-md:hidden" data-testid="challenger-sentence">
              Doubts finished work in {repo} and shows what should change. It never touches a run in flight.
            </p>
          </div>
        </div>
        {budget.data && <BudgetMeter repo={repo} budget={budget.data} />}
      </div>
      <ChallengerTabs repo={repo} current={current} />
      {children}
    </header>
  )
}
