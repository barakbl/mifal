import { TriangleAlertIcon } from 'lucide-react'
import { Link } from 'react-router'
import type { ChallengeDetail } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { Banner } from '../Banners'
import { ACTION_WORDS, cardRef, draftOf } from '../lib'

const H = 'text-xs font-semibold tracking-wide text-muted-foreground uppercase'

/** The proposal, by kind. A ticket draft is shown in full; a setting change shows its trade; a note action says what was done. */
export function ProposalPanel({ c, repo, ticketError, creating, onRetry }: {
  c: ChallengeDetail
  repo: string
  ticketError: string | null
  creating: boolean
  onRetry: () => void
}) {
  const draft = c.proposal_kind === 'ticket_draft' ? draftOf(c) : null
  return (
    <section aria-labelledby="pr-h" className="grid gap-3 rounded-xl border bg-card p-4" data-testid="proposal" data-kind={c.proposal_kind}>
      <h2 id="pr-h" className={H}>Proposal</h2>
      {ticketError && (
        <Banner tone="warn" icon={<TriangleAlertIcon />} testId="ticket-error-banner">
          <strong>GitHub did not create the ticket.</strong> {ticketError}
          <span className="mt-1 block text-xs text-muted-foreground">The draft is kept. Nothing was filed.</span>
          <button type="button" onClick={onRetry} disabled={creating} className="mt-1.5 min-h-11 text-sm font-medium underline underline-offset-2 sm:min-h-0" data-testid="ticket-retry">Retry</button>
        </Banner>
      )}
      {c.proposal_kind === 'none' && !c.proposal_text && <p className="text-sm text-muted-foreground">No change is proposed. The card asks a question for you to answer.</p>}
      {draft && (
        <div className="grid gap-2" data-testid="ticket-draft">
          <p className="text-sm font-semibold">{draft.title}</p>
          <pre className="rounded-md bg-muted px-3 py-2 font-sans text-sm whitespace-pre-wrap">{draft.body}</pre>
          <p className="text-xs text-muted-foreground">The ticket is not filed until you click Create ticket. The Challenger never files one itself.</p>
        </div>
      )}
      {c.proposal_kind === 'setting_change' && (
        <div className="grid gap-3" data-testid="setting-change">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-muted-foreground">Setting</dt><dd>{c.subject || c.kind}</dd>
            <dt className="text-muted-foreground">Proposed</dt><dd>{c.proposal_text}</dd>
          </dl>
          {c.trade && <p className="rounded-md bg-muted/60 px-3 py-2 text-sm" data-testid="trade"><span className="font-medium">You get:</span> {c.trade}</p>}
          <p className="text-xs text-muted-foreground" data-testid="setting-note">
            Setup changes are always your decision. mifal doesn&apos;t change it for you: change it in{' '}
            <Link to={repoPath(repo, '/settings')} className="font-medium text-brand underline-offset-2 hover:underline" data-testid="settings-link">Settings</Link>,
            then click I changed it.
          </p>
        </div>
      )}
      {c.proposal_kind === 'own_action' && (
        <div className="grid gap-1 text-sm" data-testid="own-action">
          {c.action && c.state === 'your_call' && <p className="font-medium" data-testid="action-words">{ACTION_WORDS[c.action] ?? c.action}</p>}
          <p>{c.proposal_text}</p>
          {(c.action_note || c.linked_note) && <code className="font-mono text-xs break-all text-muted-foreground">{c.action_note || c.linked_note}</code>}
        </div>
      )}
      {c.proposal_kind === 'none' && c.proposal_text && <p className="text-sm">{c.proposal_text}</p>}
      {c.linked_ticket != null && (
        <p className="text-sm" data-testid="linked-ticket">
          Ticket created: <Link to={repoPath(repo, `/triage/${c.linked_ticket}`)} className="font-medium text-brand underline-offset-2 hover:underline">#{c.linked_ticket}</Link> from {cardRef(c.id)}.
        </p>
      )}
      {creating && <p className="text-sm text-muted-foreground" role="status" data-testid="ticket-progress">Creating the ticket on GitHub and linking it…</p>}
    </section>
  )
}
