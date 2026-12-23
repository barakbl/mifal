import { Link, useLocation } from 'react-router'
import { Button } from '@/components/ui/button'
import type { Challenge } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { repoPath, useRepoId } from '@/lib/repo'
import { CostChip, EvidenceChip } from './ChallengeChips'
import { StateLine } from './StateLine'
import { TargetTag } from './TargetTag'
import { caseNumbers, cardRef } from './lib'

/**
 * One challenge on the board or in the ranked list (#1312 D7): target and id, the question (4 lines at most), the summary, the
 * evidence and cost chips, a thin line and the state. The facts, the fact check and "the ugly line" are in the drawer it opens.
 * An owner card has a thick left edge and its case numbers. `selected` outlines the card whose drawer is open.
 */
export function ChallengeCard({ c, now = new Date(), selected = false, error, onRetry }: { c: Challenge; now?: Date; selected?: boolean; error?: string; onRetry?: () => void }) {
  const repo = useRepoId()
  const location = useLocation()
  const owner = c.target === 'owner'
  const cases = owner ? caseNumbers(c) : []
  return (
    <article
      data-testid={`challenge-${c.id}`}
      data-state={c.state}
      data-selected={selected || undefined}
      className={cn(
        'relative grid min-w-0 gap-2.5 rounded-xl border bg-card p-3.5 shadow-[var(--shadow-card)] focus-within:ring-2 focus-within:ring-ring/60 hover:border-primary/40',
        owner && 'border-l-[3px] border-l-foreground', selected && 'border-primary ring-2 ring-primary/40',
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <TargetTag target={c.target} />
        <span className="font-mono text-xs text-muted-foreground" data-testid="card-id">{cardRef(c.id)}</span>
      </div>
      <h3 className="line-clamp-4 text-sm leading-snug font-semibold text-balance" data-testid="card-title">
        <Link
          to={{ pathname: repoPath(repo, `/challenger/${c.id}`), search: location.search }} state={{ fromBoard: true }}
          className="rounded-sm outline-none hover:underline focus-visible:underline after:absolute after:inset-0 after:rounded-xl after:content-['']"
        >{c.title}</Link>
      </h3>
      {owner && cases.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs" data-testid="card-cases">
          {cases.map((n) => <span key={n} className="rounded border bg-muted/50 px-1.5 py-0.5 font-mono">{n}</span>)}
          <span className="text-muted-foreground">{cases.length} {cases.length === 1 ? 'case' : 'cases'} in 30 days</span>
        </div>
      )}
      <p className="line-clamp-3 text-sm text-muted-foreground" data-testid="card-summary">{c.plain.summary}</p>
      <div className="flex flex-wrap items-center gap-1.5">
        <EvidenceChip level={c.evidence_level} count={c.evidence.length} factCheck={c.fact_check} />
        <CostChip amount={c.cost_amount} unit={c.cost_unit} />
      </div>
      {error ? (
        <div className="flex items-center justify-between gap-2 border-t pt-2.5 text-xs text-destructive" data-testid="card-error">
          <span role="alert">{error}</span>
          <Button type="button" variant="outline" size="sm" onClick={onRetry} className="relative z-10 max-md:h-11">Retry</Button>
        </div>
      ) : <StateLine c={c} now={now} />}
    </article>
  )
}
