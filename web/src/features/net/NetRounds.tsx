import { GitPullRequestIcon } from 'lucide-react'
import { Link } from 'react-router'
import { repoPath, useRepoId } from '@/lib/repo'
import type { ChildStatus, ChildTicket, NetLoopState } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { GAUGE_NAMES, signed } from './Gauge'

const STATUS_TONE: Record<ChildStatus, string> = {
  open: 'bg-muted text-muted-foreground',
  in_progress: 'bg-status-active/10 text-status-active-text',
  merged: 'bg-status-ok/10 text-status-ok-text',
  closed: 'bg-muted text-muted-foreground',
}
const STATUS_LABEL: Record<ChildStatus, string> = { open: 'Open', in_progress: 'In progress', merged: 'Merged', closed: 'Closed' }
const KIND_LABEL = { harness: 'Harness', scenario: 'Scenarios', gap: 'Gap' } as const

export function RoundsTable({ loop, budget, plateau }: { loop: NetLoopState; budget: number; plateau: number }) {
  const share = budget > 0 ? Math.min(100, (loop.spent_usd / budget) * 100) : 0
  return (
    <div>
      {loop.rounds.length === 0 ? (
        <p className="text-sm text-muted-foreground" data-testid="net-rounds-empty">No round has closed yet. The first one is measured when the harness is merged and the tickets of the round are done.</p>
      ) : (
        <ol className="grid gap-2">
          <li className="grid grid-cols-[3.5rem_1fr_1fr_4.5rem] gap-3 px-3 text-xs text-muted-foreground max-sm:hidden" aria-hidden>
            <span>Round</span><span>Scenarios added</span><span>Gain</span><span className="text-right">Cost</span>
          </li>
          {loop.rounds.map((r) => (
            <li key={r.n} data-testid={`round-${r.n}`} className="grid grid-cols-2 gap-x-3 gap-y-1 rounded-lg bg-muted/40 px-3 py-2 text-sm sm:grid-cols-[3.5rem_1fr_1fr_4.5rem]">
              <span className="font-medium">Round {r.n}</span>
              <span><span className="text-xs text-muted-foreground sm:hidden">Scenarios </span>+{r.scenarios_added}</span>
              <span className="col-span-2 flex flex-wrap gap-x-3 text-xs sm:col-span-1 sm:text-sm">
                {GAUGE_NAMES.map((g) => <span key={g} className="tabular-nums"><span className="text-muted-foreground">{g[0].toUpperCase()}</span> {r.delta[g] == null ? '—' : signed(r.delta[g])}</span>)}
              </span>
              <span className="col-start-2 row-start-1 text-right tabular-nums sm:col-start-auto sm:row-start-auto">{formatCost(r.cost_usd)}</span>
            </li>
          ))}
        </ol>
      )}
      <div className="mt-4" data-testid="net-spent">
        <div className="flex justify-between text-xs"><span>Spent {formatCost(loop.spent_usd)}</span><span className="text-muted-foreground">budget {formatCost(budget)}</span></div>
        <div className="mt-1 h-2 rounded-full bg-muted" role="progressbar" aria-label="Budget spent" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(share)}>
          <div className={cn('h-full rounded-full', share >= 100 ? 'bg-status-warn' : 'bg-status-active')} style={{ width: `${share}%` }} />
        </div>
        <p className="mt-2 text-xs text-muted-foreground" data-testid="net-plateau-rule">The net stops when {plateau} rounds in a row gain less than 1%, when the budget is spent, or when every target is met.</p>
      </div>
    </div>
  )
}

export function ChildList({ items }: { items: ChildTicket[] }) {
  const repo = useRepoId()
  if (items.length === 0) return <p className="text-sm text-muted-foreground" data-testid="net-children-empty">No tickets yet.</p>
  const sorted = [...items].sort((a, b) => Number(b.kind === 'harness') - Number(a.kind === 'harness') || a.issue - b.issue)
  return (
    <ul className="grid gap-2">
      {sorted.map((c) => (
        <li key={c.issue} data-testid={`child-${c.issue}`} data-status={c.status} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-muted/40 px-3 py-2 text-sm">
          <Link to={repoPath(repo, `/?issue=${c.issue}`)} className="inline-flex min-h-11 items-center font-medium tabular-nums underline-offset-2 hover:underline md:min-h-0" data-testid={`ticket-link-${c.issue}`}>#{c.issue}</Link>
          <span>{KIND_LABEL[c.kind]}{c.kind !== 'harness' && c.targets.length > 0 && <span className="text-muted-foreground"> · {c.targets.length} item{c.targets.length === 1 ? '' : 's'}</span>}</span>
          <span className={cn('rounded-full px-2 py-px text-xs font-medium', STATUS_TONE[c.status])}>{STATUS_LABEL[c.status]}</span>
          {c.pr != null && <span className="inline-flex items-center gap-1 text-xs text-muted-foreground"><GitPullRequestIcon className="size-3" aria-hidden />PR #{c.pr}</span>}
          <span className="ml-auto text-xs text-muted-foreground tabular-nums">{formatCost(c.cost_usd)}</span>
        </li>
      ))}
    </ul>
  )
}
