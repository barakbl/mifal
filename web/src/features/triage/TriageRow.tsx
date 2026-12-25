import { ClockIcon, ExternalLinkIcon, GitBranchIcon, TriangleAlertIcon, XCircleIcon } from 'lucide-react'
import { AuthorNote } from '@/features/owner/AuthorNote'
import { Link } from 'react-router'
import type { TriageTicket } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { triageTicketPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { SuggestionChip } from './SuggestionChip'

/** One grid for the row and its skeleton: checkbox, text, chip. The chip drops under the text below `md`. */
export const ROW_GRID = 'grid grid-cols-[auto_minmax(0,1fr)] items-start gap-x-3 gap-y-2 px-3 py-3 md:grid-cols-[auto_minmax(0,1fr)_minmax(0,14rem)] md:items-center sm:px-4'
export const CHIP_SLOT = 'col-start-2 min-w-0 md:col-start-3 md:justify-self-end'

export function TriageRow({ ticket, repoName, selected, onToggle, onClose, error, now, queue, age }: { ticket: TriageTicket; onClose: () => void; error?: string; repoName: string; selected: boolean; onToggle: () => void; now: number; queue: number[]; age: string }) {
  return (
    <li data-testid="triage-row" data-selected={selected} className={cn(ROW_GRID, 'relative transition-colors hover:bg-muted/40 max-md:min-h-11', selected && 'bg-brand/5')}>
      <label className="relative z-10 -m-2.5 grid size-11 place-items-center md:-m-2 md:size-9" onClick={(e) => e.stopPropagation()}>
        <input
          type="checkbox"
          data-testid="triage-select"
          aria-label={`Select ${ticket.title}`}
          checked={selected}
          onChange={onToggle}
          className="size-4 accent-[var(--brand)]"
        />
      </label>
      <div className="min-w-0">
        <Link
          to={triageTicketPath(ticket.repo, ticket.number)}
          state={{ queue, age }}
          data-testid="triage-title"
          className="flex items-center rounded-sm text-sm font-medium outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring"
        >
          <span className="truncate">{ticket.title}</span>
        </Link>
        <p className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
          <span className="inline-flex min-w-0 items-center gap-1"><GitBranchIcon className="size-3 shrink-0" aria-hidden /><span className="truncate">{repoName}</span></span>
          {ticket.url ? (
            <a
              href={ticket.url}
              target="_blank"
              rel="noreferrer noopener"
              data-testid="triage-issue-link"
              onClick={(e) => e.stopPropagation()}
              aria-label={`Open issue #${ticket.number} on GitHub`}
              className="relative z-10 inline-flex items-center gap-0.5 rounded-sm underline-offset-2 outline-none hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring touch-target-inline"
            >
              #{ticket.number}<ExternalLinkIcon className="size-3" aria-hidden />
            </a>
          ) : <span>#{ticket.number}</span>}
          <span className="inline-flex items-center gap-1 tabular-nums"><ClockIcon className="size-3 shrink-0" aria-hidden />{formatRelative(ticket.arrived_at, now)}</span>
        </p>
        <AuthorNote writtenBy={ticket.written_by} className="mt-0.5" />
        {error && (
          <p role="alert" data-testid="close-row-error" className="relative z-10 mt-1 flex items-start gap-1.5 break-words text-xs text-status-fail-text">
            <TriangleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden /><span>{error}</span>
          </p>
        )}
      </div>
      <div className={cn(CHIP_SLOT, 'relative z-10 flex items-center gap-2 md:justify-end')}>
        <SuggestionChip suggestion={ticket.suggestion} />
        <button
          type="button" data-testid="triage-row-close" aria-label={`Close #${ticket.number}`}
          onClick={onClose}
          className="ml-auto grid size-11 shrink-0 place-items-center rounded-lg text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring md:size-8"
        >
          <XCircleIcon className="size-4" aria-hidden />
        </button>
      </div>
    </li>
  )
}
