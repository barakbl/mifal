import { Link } from 'react-router'
import { ChallengerFooter } from '@/features/challenger/ChallengerLinks'
import { useFeature } from '@/features/toggles/useFeature'
import type { TriageTicket } from '@/lib/api/types'
import { triageTicketPath } from '@/lib/repo'
import { RegressionGuess } from './RegressionGuess'

/** A ticket labelled `bug` (server `regression.BUG_LABELS`). */
export const isBug = (t: TriageTicket) => t.labels.some((l) => l.toLowerCase() === 'bug')

/** "Bugs found after merge": each bug of the list with the Challenger's guess of the ticket behind it (#1215). Nothing
 *  while the Challenger toggle is off. */
export function BugsAfterMerge({ items, now, repoName }: { items: TriageTicket[]; now: number; repoName: (id: string) => string }) {
  const on = useFeature('mifal-1204-challenger') === true
  const bugs = items.filter(isBug)
  if (!on || bugs.length === 0) return null
  const repos = [...new Set(bugs.map((t) => t.repo))]
  return (
    <section className="mb-4 overflow-hidden rounded-xl border bg-card" data-testid="triage-bugs" aria-labelledby="triage-bugs-h">
      <h2 id="triage-bugs-h" className="border-b px-3 py-2 text-sm font-semibold sm:px-4">Bugs found after merge <span className="font-normal text-muted-foreground">· {bugs.length}</span></h2>
      <ul className="divide-y">
        {bugs.map((t) => (
          <li key={`${t.repo}#${t.number}`} className="space-y-2 px-3 py-3 sm:px-4" data-testid="triage-bug-row">
            <div className="min-w-0">
              <Link to={triageTicketPath(t.repo, t.number)} className="block break-words rounded-sm text-sm font-medium outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring">{t.title}</Link>
              <p className="text-xs text-muted-foreground">{repoName(t.repo)} · #{t.number}</p>
            </div>
            <RegressionGuess repo={t.repo} number={t.number} now={now} />
          </li>
        ))}
      </ul>
      {repos.map((r) => (
        <div key={r} className="border-t px-3 py-2 sm:px-4" data-testid="triage-bugs-footer">
          {repos.length > 1 && <p className="mb-1 text-xs font-medium text-muted-foreground">{repoName(r)}</p>}
          <ChallengerFooter repo={r} />
        </div>
      ))}
    </section>
  )
}
