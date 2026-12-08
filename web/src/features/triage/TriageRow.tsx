import { ClockIcon, ExternalLinkIcon, GitBranchIcon } from 'lucide-react'
import { Link } from 'react-router'
import type { TriageTicket } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { SuggestionChip } from './SuggestionChip'
import { canApply, triageTicketPath } from './lib'

/** One grid for the row and its skeleton: checkbox, text, chip. The chip drops under the text below `md`. */
export const ROW_GRID = 'grid grid-cols-[auto_minmax(0,1fr)] items-start gap-x-3 gap-y-2 px-3 py-3 md:grid-cols-[auto_minmax(0,1fr)_minmax(0,14rem)] md:items-center sm:px-4'
export const CHIP_SLOT = 'col-start-2 min-w-0 md:col-start-3 md:justify-self-end'

export function TriageRow({ ticket, repoName, selected, onToggle, now }: { ticket: TriageTicket; repoName: string; selected: boolean; onToggle: () => void; now: number }) {
  const applicable = canApply(ticket)
  return (
    <li data-testid="triage-row" data-selected={selected} className={cn(ROW_GRID, 'transition-colors', selected && 'bg-brand/5')}>
      <label className="-m-2.5 grid size-11 place-items-center md:-m-2 md:size-9" title={applicable ? undefined : 'No suggestion to apply: open it and pick a board'}>
        <input
          type="checkbox"
          data-testid="triage-select"
          aria-label={`Select ${ticket.title}`}
          checked={selected}
          disabled={!applicable}
          onChange={onToggle}
          className="size-4 accent-[var(--brand)] disabled:cursor-not-allowed disabled:opacity-40"
        />
      </label>
      <div className="min-w-0">
        <Link
          to={triageTicketPath(ticket.repo, ticket.number)}
          data-testid="triage-title"
          className="block truncate text-sm font-medium outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring max-md:py-0.5"
        >
          {ticket.title}
        </Link>
        <p className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
          <span className="inline-flex min-w-0 items-center gap-1"><GitBranchIcon className="size-3 shrink-0" aria-hidden /><span className="truncate">{repoName}</span></span>
          {ticket.url ? (
            <a
              href={ticket.url}
              target="_blank"
              rel="noreferrer noopener"
              data-testid="triage-issue-link"
              aria-label={`Open issue #${ticket.number} on GitHub`}
              className="inline-flex items-center gap-0.5 rounded-sm underline-offset-2 outline-none hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-6"
            >
              #{ticket.number}<ExternalLinkIcon className="size-3" aria-hidden />
            </a>
          ) : <span>#{ticket.number}</span>}
          <span className="inline-flex items-center gap-1 tabular-nums"><ClockIcon className="size-3 shrink-0" aria-hidden />{formatRelative(ticket.arrived_at, now)}</span>
        </p>
      </div>
      <div className={CHIP_SLOT}><SuggestionChip suggestion={ticket.suggestion} /></div>
    </li>
  )
}
