import { ExternalLinkIcon } from 'lucide-react'
import { AuthorNote } from '@/features/owner/AuthorNote'
import { Badge } from '@/components/ui/badge'
import type { TriageTicket } from '@/lib/api/types'
import { ticketAge } from './lib'

/** Title, repo, GitHub link and age. Not sticky: the app top bar never sits over it. */
export function TicketHeader({ ticket, repoName }: { ticket: TriageTicket; repoName: string }) {
  return (
    <section aria-labelledby="triage-title" data-testid="triage-ticket" className="rounded-xl border bg-card p-4 sm:p-5">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span data-testid="triage-repo" className="font-medium text-foreground">{repoName}</span>
        <span aria-hidden>·</span>
        {ticket.url ? (
          <a
            href={ticket.url} target="_blank" rel="noreferrer" data-testid="triage-link"
            className="inline-flex items-center gap-1 rounded underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
          >
            #{ticket.number} on GitHub<ExternalLinkIcon className="size-3" aria-hidden />
          </a>
        ) : (
          <span>#{ticket.number}</span>
        )}
        <span aria-hidden>·</span>
        <span data-testid="triage-age">{ticketAge(ticket.arrived_at)}</span>
        {ticket.author && <><span aria-hidden>·</span><span>by {ticket.author}</span></>}
      </p>
      <AuthorNote writtenBy={ticket.written_by} className="mt-2" />
      <h1 id="triage-title" className="mt-2 text-xl leading-snug font-semibold tracking-tight break-words sm:text-2xl">{ticket.title}</h1>
      {ticket.labels.length > 0 && (
        <ul aria-label="Labels on GitHub" className="mt-3 flex flex-wrap gap-1.5">
          {ticket.labels.map((l) => <li key={l}><Badge variant="secondary">{l}</Badge></li>)}
        </ul>
      )}
    </section>
  )
}
