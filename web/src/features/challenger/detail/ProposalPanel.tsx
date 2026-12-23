import { CheckIcon, CircleDashedIcon, CopyIcon, FileTextIcon, LoaderCircleIcon, TicketIcon, TriangleAlertIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Link } from 'react-router'
import type { ChallengeDetail } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { Banner } from '../Banners'
import { ACTION_WORDS, cardRef, draftOf } from '../lib'

const H = 'flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase [&_svg]:size-3.5'

/** The proposal, by kind. A ticket draft is shown in full; a setting change shows what it costs in the drawer (#1288); a note action says what was done. */
export function ProposalPanel({ c, repo, ticketError, creating, onRetry, read, onRead }: {
  c: ChallengeDetail
  repo: string
  ticketError: string | null
  creating: boolean
  onRetry: () => void
  /** the whole draft was opened (or it fits whole) */
  read: boolean
  onRead: () => void
}) {
  const draft = c.proposal_kind === 'ticket_draft' ? draftOf(c) : null
  return (
    <section aria-labelledby="pr-h" className="grid gap-3 rounded-xl border bg-card p-4" data-testid="proposal" data-kind={c.proposal_kind}>
      <h2 id="pr-h" className={H}><TicketIcon aria-hidden />Proposal</h2>
      {ticketError && (
        <Banner tone="warn" icon={<TriangleAlertIcon />} testId="ticket-error-banner">
          <strong>GitHub did not create the ticket.</strong> {ticketError}
          <span className="mt-1 block text-xs text-muted-foreground">The draft is kept. Nothing was filed.</span>
          <span className="mt-2 flex flex-wrap gap-2">
            <Button type="button" variant="outline" size="sm" onClick={onRetry} disabled={creating} className="max-md:h-11" data-testid="ticket-retry">Try again</Button>
            <Button type="button" variant="ghost" size="sm" className="max-md:h-11" data-testid="ticket-copy" onClick={() => {
              if (!draft) return
              navigator.clipboard.writeText(`${draft.title}\n\n${draft.body}`).then(() => toast.success('Draft copied'), () => toast.error('Could not copy the draft'))
            }}><CopyIcon aria-hidden />Copy draft</Button>
          </span>
        </Banner>
      )}
      {c.proposal_kind === 'none' && !c.proposal_text && <p className="text-sm text-muted-foreground">No change is proposed. The card asks a question for you to answer.</p>}
      {draft && (
        <div className="grid gap-2 overflow-hidden rounded-lg border" data-testid="ticket-draft">
          <p className="flex items-center gap-2 border-b bg-muted/50 px-3 py-2 text-sm font-semibold"><FileTextIcon className="size-4" aria-hidden />{draft.title}</p>
          <div className="relative px-3">
            <pre className={`font-sans text-sm whitespace-pre-wrap ${read ? '' : 'max-h-40 overflow-hidden text-muted-foreground'}`} data-testid="ticket-draft-body">{draft.body}</pre>
            {!read && <div className="pointer-events-none absolute inset-x-0 bottom-0 h-12 bg-gradient-to-t from-card" aria-hidden />}
          </div>
          {!read && (
            <div className="flex flex-wrap items-center justify-between gap-2 px-3 pb-3">
              <p className="text-xs text-muted-foreground">Read the whole draft before you create it.</p>
              <Button type="button" variant="outline" size="sm" className="max-md:h-11" onClick={onRead} data-testid="ticket-read-full">Read in full</Button>
            </div>
          )}
          {read && <p className="px-3 pb-3 text-xs text-muted-foreground">The ticket is not filed until you click Create ticket. The Challenger never files one itself.</p>}
        </div>
      )}
      {c.proposal_kind === 'setting_change' && (
        <div className="grid gap-3" data-testid="setting-change">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-muted-foreground">Setting</dt><dd>{c.subject || c.kind}</dd>
            <dt className="text-muted-foreground">Proposed</dt><dd>{c.proposal_text}</dd>
          </dl>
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
      {(creating || c.linked_ticket != null) && c.proposal_kind === 'ticket_draft' && (
        <ol className="grid gap-1.5 text-sm" data-testid="ticket-progress" role="status">
          <Step done label="Draft saved" />
          <Step done={c.linked_ticket != null} active={creating} label="Creating the issue on GitHub" />
          <Step done={c.linked_ticket != null} label={c.linked_ticket != null ? `#${c.linked_ticket} created and linked` : '#… created and linked'} />
        </ol>
      )}
      {c.trade && (
        <div className="grid gap-1 border-t pt-3" data-testid="cost">
          <h3 className="text-xs font-semibold text-muted-foreground">What it costs</h3>
          <p className="text-sm break-words" data-testid="cost-trade">{c.trade}</p>
        </div>
      )}
    </section>
  )
}

function Step({ done, active = false, label }: { done: boolean; active?: boolean; label: string }) {
  const Icon = done ? CheckIcon : active ? LoaderCircleIcon : CircleDashedIcon
  return <li className={`flex items-center gap-2 ${done || active ? '' : 'text-muted-foreground'}`}><Icon className={`size-4 ${active && !done ? 'animate-spin' : ''}`} aria-hidden />{label}</li>
}
