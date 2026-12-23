import { RouteIcon } from 'lucide-react'
import { Link } from 'react-router'
import type { ChallengeDetail } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { dayLabel, OUTCOME_LABEL } from '../lib'

const STANDING: Record<string, string> = { pending: 'Waiting for the data', worked: 'It worked', did_not_work: 'It did not work' }
const FOLLOWUP: Record<string, string> = {
  retired: 'The ticket merged and the note was retired.', already_retired: 'The ticket merged; the note was already retired.',
  not_fixed: 'The ticket merged but the fact check still says the claim holds.', over_limit: 'The ticket merged; the fact check was over its limit.',
  error: 'The ticket merged; the fact check could not run.',
}

const num = (metric: string, v: number): string => (metric === 'cost_per_ticket_usd' ? `$${v.toFixed(2)}` : metric === 'rework_share' ? `${Math.round(v * 100)}%` : String(Math.round(v * 10) / 10))

/** How far the number has come toward its goal, 0 to 1: from the baseline to the target the effect asks for. */
function progress(e: NonNullable<ChallengeDetail['effect']>, now: number): number {
  const base = e.baseline ?? 0
  if (base === 0) return 0
  const target = e.direction === 'down' ? base * (1 - e.size) : base * (1 + e.size)
  const span = target - base
  return span === 0 ? 0 : Math.min(1, Math.max(0, (now - base) / span))
}

/** After an apply: what should improve, by when, where it stands now (number, from how many runs, bar), and how it ended. */
export function FollowThrough({ c, repo }: { c: ChallengeDetail; repo: string }) {
  const e = c.effect
  const now = c.standing?.value ?? e?.result ?? null
  const runs = c.standing?.n ?? 0
  const pct = e && now != null ? Math.round(progress(e, now) * 100) : 0
  return (
    <section aria-labelledby="ft-h" className="grid gap-3 rounded-xl border bg-card p-4" data-testid="follow-through">
      <h2 id="ft-h" className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase [&_svg]:size-3.5"><RouteIcon aria-hidden />Follow-through</h2>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
        <dt className="text-muted-foreground">Expected</dt><dd data-testid="ft-effect">{e?.text || c.trade || 'None stated'}</dd>
        {e && <><dt className="text-muted-foreground">Deadline</dt><dd data-testid="ft-due">{dayLabel(e.due_at)} · {e.window_days} days from {dayLabel(e.applied_at)}</dd></>}
        <dt className="text-muted-foreground">Standing</dt>
        <dd className="grid gap-1.5" data-testid="ft-standing">
          <span>{e ? STANDING[e.status] ?? e.status : 'Not measured'}</span>
          {e && now != null && (
            <>
              <span className="tabular-nums" data-testid="ft-number">
                {num(e.metric, now)} now{e.baseline != null && `, from ${num(e.metric, e.baseline)}`}{runs > 0 && ` · from ${runs} ${runs === 1 ? 'run' : 'runs'}`}
              </span>
              <span className="block h-1.5 overflow-hidden rounded-full bg-muted" role="img" aria-label={`${pct}% of the way to the goal`}>
                <span className="block h-full rounded-full bg-foreground" style={{ width: `${pct}%` }} />
              </span>
            </>
          )}
          {e && now == null && e.status === 'pending' && <span className="text-xs text-muted-foreground">No data yet: no run has ended since the change.</span>}
        </dd>
        <dt className="text-muted-foreground">End result</dt><dd data-testid="ft-outcome">{c.outcome ? OUTCOME_LABEL[c.outcome] : 'Not decided yet'}</dd>
        {c.linked_ticket != null && <><dt className="text-muted-foreground">Ticket</dt><dd><Link to={repoPath(repo, `/triage/${c.linked_ticket}`)} className="text-brand underline-offset-2 hover:underline">#{c.linked_ticket}</Link></dd></>}
        {c.followup?.result && <><dt className="text-muted-foreground">After merge</dt><dd data-testid="ft-followup">{FOLLOWUP[c.followup.result] ?? c.followup.result}</dd></>}
      </dl>
    </section>
  )
}
