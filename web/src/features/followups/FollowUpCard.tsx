import { Hint } from '@/components/hint'
import { memo, useState } from 'react'
import { ExternalLinkIcon, TicketPlusIcon, XIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { FollowUp } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { repoPath } from '@/lib/repo'
import { SaveAsIdeaButton } from '@/features/ideas/SaveAsIdeaButton'

export const IMPACT_STYLE: Record<string, string> = {
  high: 'bg-destructive/10 text-destructive dark:bg-destructive/20',
  medium: 'bg-amber-500/15 text-amber-700 dark:text-amber-400',
  low: 'bg-sky-500/15 text-sky-700 dark:text-sky-400',
}
const IMPACT_LABEL: Record<string, string> = { high: 'High impact', medium: 'Medium impact', low: 'Low impact' }

export function ImpactBadge({ impact }: { impact: string | null }) {
  if (!impact) return <Badge variant="outline" className="text-muted-foreground">Unranked</Badge>
  return <Badge className={cn('border-transparent', IMPACT_STYLE[impact])} data-testid="impact-badge" data-impact={impact}>{IMPACT_LABEL[impact] ?? impact}</Badge>
}

export function when(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

/** The fix is clamped to 3 lines until the reader asks for the rest. */
function longFix(text: string): boolean {
  return text.length > 200 || text.split('\n').length > 3
}

export interface CardProps {
  item: FollowUp
  repo: string
  selected: boolean
  locked: boolean
  /** Ranked view: the card says which ticket it belongs to. */
  showTicket?: boolean
  onSelect: (id: number, on: boolean) => void
  onClose: (item: FollowUp) => void
  onCreate: (item: FollowUp) => void
}

function Card({ item, repo, selected, locked, showTicket, onSelect, onClose, onCreate }: CardProps) {
  const [open, setOpen] = useState(false)
  const where = item.file ? `${item.file}${item.line ? `:${item.line}` : ''}` : null
  const href = item.file_url ?? item.pr_url ?? null
  const clamp = !!item.detail && longFix(item.detail)
  return (
    <li
      data-testid="follow-up"
      data-locked={locked || undefined}
      aria-busy={locked || undefined}
      className={cn(
        'flex gap-3 rounded-xl border bg-card p-3 [contain-intrinsic-size:auto_9rem] [content-visibility:auto] sm:p-4',
        selected && 'border-primary/50 bg-primary/5', locked && 'opacity-60',
      )}
    >
      <label className="mt-1 flex size-4 shrink-0 cursor-pointer items-center justify-center max-md:-m-3 max-md:size-11">
        <input
          type="checkbox"
          className="size-4 cursor-pointer accent-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring max-md:size-5"
          aria-label={`Select: ${item.summary}`}
          checked={selected}
          disabled={locked}
          onChange={(e) => onSelect(item.id, e.target.checked)}
        />
      </label>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <ImpactBadge impact={item.impact} />
          {item.effort && <Hint text={"Effort"}><Badge variant="outline" aria-label={`Effort ${item.effort}`}>Effort {item.effort}</Badge></Hint>}
          {item.category && <Badge variant="secondary">{item.category}</Badge>}
          {(item.seen ?? 1) > 1 && <Hint text={"Reported by several runs"}><Badge variant="outline" data-testid="seen-badge">seen ×{item.seen}</Badge></Hint>}
          {item.ranked_by === 'backfill' && (
            <Hint text={"Ranked after the review, from the saved text"}><span className="text-xs text-muted-foreground italic" data-testid="ranked-later">ranked later</span></Hint>
          )}
        </div>
        <p className="font-medium break-words">{item.summary}</p>
        {showTicket && (
          <p className="text-xs text-muted-foreground" data-testid="follow-up-ticket">
            #{item.run_ticket}{item.ticket_title ? ` ${item.ticket_title}` : ''}
          </p>
        )}
        {item.detail && (
          <div>
            <p className={cn('text-sm break-words whitespace-pre-wrap text-muted-foreground', !open && clamp && 'line-clamp-3')} data-testid="follow-up-fix">{item.detail}</p>
            {clamp && (
              <button
                type="button"
                className="mt-0.5 rounded-sm text-xs font-medium text-primary underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-ring max-md:py-2"
                aria-expanded={open}
                onClick={() => setOpen((o) => !o)}
              >
                {open ? 'Show less' : 'Show more'}
              </button>
            )}
          </div>
        )}
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          {where && (href ? (
            <a href={href} target="_blank" rel="noopener noreferrer" data-testid="follow-up-file" className="inline-flex items-center gap-1 font-mono break-all underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-ring">
              {where}<ExternalLinkIcon className="size-3 shrink-0" aria-hidden />
              <span className="sr-only">(opens on GitHub)</span>
            </a>
          ) : <span className="font-mono break-all" data-testid="follow-up-file">{where}</span>)}
          {item.reviewer && <span data-testid="follow-up-reviewer">{item.reviewer}</span>}
          <time dateTime={item.created_at}>{when(item.created_at)}</time>
          <Link
            to={repoPath(repo, `/runs/${encodeURIComponent(item.run_ticket)}/${item.run_seq}`)}
            data-testid="follow-up-run"
            className="rounded-sm font-mono underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-ring"
          >
            Run #{item.run_ticket}/{item.run_seq}
          </Link>
        </p>
        <div className="flex flex-wrap gap-2 pt-1 max-sm:w-full">
          <Button type="button" size="sm" className="max-md:h-11 max-sm:flex-auto" disabled={locked} onClick={() => onCreate(item)}>
            <TicketPlusIcon /> Create ticket
          </Button>
          <Hint text="Close without creating a ticket" focusable={false} className="max-sm:flex-auto"><Button type="button" size="sm" variant="outline" className="max-md:h-11 max-sm:w-full" disabled={locked} onClick={() => onClose(item)} aria-label={`Close: ${item.summary}`}>
            <XIcon /> Close
          </Button></Hint>
          <SaveAsIdeaButton text={item.detail ? `${item.summary}\n\n${item.detail}` : item.summary} detail={`run #${item.run_ticket} · follow-up`} className="max-sm:flex-auto" />
        </div>
      </div>
    </li>
  )
}

export const FollowUpCard = memo(Card)
