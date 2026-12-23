import { Link } from 'react-router'
import { TicketIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { Idea, IdeaTicket, IdeaTicketStep } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'

const STEPS: { id: IdeaTicketStep; label: string }[] = [
  { id: 'ticket', label: 'Ticket' }, { id: 'queued', label: 'Queued' }, { id: 'running', label: 'Running' }, { id: 'pr', label: 'PR' }, { id: 'merged', label: 'Merged' },
]

export function TicketRef({ n, slug, prefix = '' }: { n: number; slug?: string; prefix?: string }) {
  return slug
    ? <a href={`https://github.com/${slug}/issues/${n}`} target="_blank" rel="noreferrer noopener" className="font-semibold text-blue-600 underline-offset-2 hover:underline dark:text-blue-400">{prefix}#{n}</a>
    : <span className="font-semibold">{prefix}#{n}</span>
}

/** The five steps of a ticket: the ones passed are tinted, the current one is filled. */
function StepChips({ step }: { step: IdeaTicketStep }) {
  const at = STEPS.findIndex((s) => s.id === step)
  return (
    <ol aria-label="Progress" data-testid="ticket-steps" className="flex flex-wrap gap-1 text-xs">
      {STEPS.map((s, i) => (
        <li
          key={s.id}
          aria-current={i === at ? 'step' : undefined}
          className={cn('rounded px-2 py-1', i < at && 'bg-blue-100 text-blue-950 dark:bg-blue-400/20 dark:text-blue-100', i === at && 'bg-blue-600 font-semibold text-white', i > at && 'bg-muted text-muted-foreground')}
        >
          {s.label}
        </li>
      ))}
    </ol>
  )
}

function where(t: IdeaTicket): string {
  const parts: string[] = []
  if (t.board) parts.push(`on ${t.board}`)
  if (t.column) parts.push(t.column)
  if (t.pr_number != null) parts.push(`PR #${t.pr_number}${t.step === 'pr' ? ' waits for your review' : ''}`)
  return parts.join(' · ')
}

/** In work (#1304 D19): the ticket(s) with board, column, PR and the five steps, and Open on Board. A split idea has one
 *  line per ticket with its title and column. */
export function TicketBanner({ idea, repo, slug }: { idea: Idea; repo: string; slug?: string }) {
  const tickets = idea.tickets?.length ? idea.tickets : (idea.ticket_numbers ?? []).map((number): IdeaTicket => ({ number, title: '', state: null, column: '', board: '', step: 'ticket', pr_number: null }))
  if (tickets.length === 0) return null
  const first = tickets[0]
  const boardPath = repoPath(repo, first.board ? `/w/${encodeURIComponent(first.board)}` : '/')
  const open = <Button render={<Link to={boardPath} />} variant="outline" size="sm" className="shrink-0 max-md:h-11 max-md:w-full">Open on Board</Button>
  if (tickets.length > 1) {
    return (
      <div data-testid="ticket-banner" className="flex flex-col gap-3 rounded-xl border bg-muted/40 p-4 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          <TicketIcon className="size-4 shrink-0 text-blue-600" aria-hidden />
          <p className="min-w-48 flex-1"><strong>In work → </strong>split into {tickets.length} tickets</p>
          {open}
        </div>
        <ul className="flex flex-col gap-2">
          {tickets.map((t) => (
            <li key={t.number} data-testid="ticket-line" className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <TicketRef n={t.number} slug={slug} />
              <span className="min-w-0 flex-1 break-words">{t.title}</span>
              <span className="text-muted-foreground">{t.column || t.state}</span>
            </li>
          ))}
        </ul>
      </div>
    )
  }
  return (
    <div data-testid="ticket-banner" className="flex flex-col gap-2 rounded-xl border bg-muted/40 p-4 text-sm">
      <div className="flex flex-wrap items-start gap-3">
        <TicketIcon className="mt-0.5 size-4 shrink-0 text-blue-600" aria-hidden />
        <div className="min-w-48 flex-1">
          <p><strong>In work → </strong><TicketRef n={first.number} slug={slug} />{!where(first) && idea.ticket_state ? <span className="text-muted-foreground"> · {idea.ticket_state}</span> : null}</p>
          {where(first) && <p className="mt-1 text-muted-foreground">{where(first)}</p>}
        </div>
        {open}
      </div>
      <div className="sm:pl-7"><StepChips step={first.step} /></div>
    </div>
  )
}
