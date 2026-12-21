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

/** After an apply: what should improve, by when, where it stands, and how it ended. */
export function FollowThrough({ c, repo }: { c: ChallengeDetail; repo: string }) {
  const e = c.effect
  return (
    <section aria-labelledby="ft-h" className="grid gap-3 rounded-xl border bg-card p-4" data-testid="follow-through">
      <h2 id="ft-h" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">Follow-through</h2>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
        <dt className="text-muted-foreground">Expected effect</dt><dd data-testid="ft-effect">{e?.text || c.trade || 'None stated'}</dd>
        {e && <><dt className="text-muted-foreground">Judged by</dt><dd data-testid="ft-due">{dayLabel(e.due_at)} · {e.window_days} days from {dayLabel(e.applied_at)}</dd></>}
        <dt className="text-muted-foreground">Standing</dt><dd data-testid="ft-standing">{e ? STANDING[e.status] ?? e.status : 'Not measured'}</dd>
        <dt className="text-muted-foreground">End result</dt><dd data-testid="ft-outcome">{c.outcome ? OUTCOME_LABEL[c.outcome] : 'Not decided yet'}</dd>
        {c.linked_ticket != null && <><dt className="text-muted-foreground">Ticket</dt><dd><Link to={repoPath(repo, `/triage/${c.linked_ticket}`)} className="text-brand underline-offset-2 hover:underline">#{c.linked_ticket}</Link></dd></>}
        {c.followup?.result && <><dt className="text-muted-foreground">After merge</dt><dd data-testid="ft-followup">{FOLLOWUP[c.followup.result] ?? c.followup.result}</dd></>}
      </dl>
    </section>
  )
}
