import { memo } from 'react'
import { Link } from 'react-router'
import { ArchiveIcon, ArchiveRestoreIcon, CheckIcon, Trash2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Hint } from '@/components/hint'
import { cn } from '@/lib/utils'
import type { Idea } from '@/lib/api/types'
import { repoPath, useOptionalRepoId } from '@/lib/repo'
import { MATURITIES, SOURCE_LABEL, STATUSES } from './lib'

const TINT: Record<Idea['maturity'], string> = {
  spark: 'border-amber-200 bg-amber-50 dark:border-amber-800/50 dark:bg-amber-950/30',
  shaping: 'border-sky-200 bg-sky-50 dark:border-sky-800/50 dark:bg-sky-950/30',
  ready: 'border-violet-200 bg-violet-50 dark:border-violet-800/50 dark:bg-violet-950/30',
  in_work: 'border-blue-200 bg-blue-50 dark:border-blue-800/50 dark:bg-blue-950/30',
  closed: 'border-border bg-muted/50 text-muted-foreground',
}

/** "12 h", "3 d": how long ago, in the compact form of the board cards. */
export function ago(iso: string, now = Date.now()): string {
  const min = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60000))
  if (Number.isNaN(min)) return ''
  if (min < 60) return `${min} min`
  if (min < 60 * 24) return `${Math.round(min / 60)} h`
  return `${Math.round(min / 60 / 24)} d`
}

/** What the owner can do to an idea from its card (R74 confirm Ready, R76 close, reopen, delete). */
export interface IdeaActions {
  onReady: (idea: Idea) => void
  onClose: (idea: Idea) => void
  onReopen: (idea: Idea) => void
  onDelete: (idea: Idea) => void
}

interface Props { idea: Idea; showMaturity: boolean; highlight?: boolean; actions?: IdeaActions }

/** One idea: title, tags, maturity, status, source and, for an In work idea, its ticket. The detail screen is a later ticket,
 *  title opens it. Memoised and `content-visibility: auto`, so 200 cards stay cheap. */
export const IdeaCard = memo(function IdeaCard({ idea, showMaturity, highlight, actions }: Props) {
  const status = STATUSES.find((s) => s.id === idea.status)?.label ?? idea.status
  const maturity = MATURITIES.find((m) => m.id === idea.maturity)?.label ?? idea.maturity
  const repo = useOptionalRepoId()
  return (
    <li
      data-testid="idea-card"
      data-idea-id={idea.id}
      data-maturity={idea.maturity}
      className={cn('relative rounded-lg border p-3 text-sm shadow-xs [contain-intrinsic-size:auto_112px] [content-visibility:auto]', TINT[idea.maturity], highlight && 'ring-2 ring-ring')}
    >
      <p className="text-base leading-snug font-medium break-words md:text-[0.95rem]">
        {repo ? <Link to={repoPath(repo, `/ideas/${idea.id}`)} className="after:absolute after:inset-0 hover:underline focus-visible:underline">{idea.title}</Link> : idea.title}
      </p>
      {idea.tags.length > 0 && (
        <ul className="mt-1.5 flex flex-wrap gap-x-2 gap-y-0.5 text-xs text-muted-foreground" aria-label="Tags">
          {idea.tags.map((t) => <li key={t}>#{t}</li>)}
        </ul>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        {showMaturity && <span className="rounded bg-background/70 px-1.5 py-0.5 font-medium text-foreground">{maturity}</span>}
        <span data-testid="idea-status" className={cn(idea.status !== 'active' && 'font-medium text-foreground')}>{status}</span>
        {idea.maturity === 'in_work' && idea.ticket_number != null && <span className="font-semibold text-foreground">#{idea.ticket_number}</span>}
        {idea.ready_suggested && idea.maturity !== 'ready' && <span className="rounded bg-violet-200 px-1.5 py-0.5 font-medium text-violet-900 dark:bg-violet-900/60 dark:text-violet-100">Ready?</span>}
        <span data-testid="idea-source">{SOURCE_LABEL[idea.source_kind] ?? idea.source_kind}</span>
        <span className="ml-auto tabular-nums">{ago(idea.created_at)}</span>
      </div>
      {actions && (
        <div className="relative mt-2 flex items-center gap-1" data-testid="idea-actions">
          {idea.ready_suggested && (
            <Button type="button" size="sm" variant="outline" className="max-md:h-11" onClick={() => actions.onReady(idea)}>
              <CheckIcon aria-hidden />Confirm Ready
            </Button>
          )}
          <span className="ml-auto flex items-center gap-1">
            {idea.maturity === 'closed' ? (
              <Hint text="Reopen this idea" focusable={false}>
                <Button type="button" size="sm" variant="ghost" aria-label={`Reopen: ${idea.title}`} className="max-md:h-11" onClick={() => actions.onReopen(idea)}>
                  <ArchiveRestoreIcon className="size-4" aria-hidden /><span className="md:sr-only">Reopen</span>
                </Button>
              </Hint>
            ) : idea.maturity !== 'in_work' && (
              <Hint text="Close this idea (kept, searchable, can be reopened)" focusable={false}>
                <Button type="button" size="sm" variant="ghost" aria-label={`Close: ${idea.title}`} className="max-md:h-11" onClick={() => actions.onClose(idea)}>
                  <ArchiveIcon className="size-4" aria-hidden /><span className="md:sr-only">Close</span>
                </Button>
              </Hint>
            )}
            <Hint text="Delete permanently (short undo)" focusable={false}>
              <Button type="button" size="sm" variant="ghost" aria-label={`Delete: ${idea.title}`} className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive max-md:h-11" onClick={() => actions.onDelete(idea)}>
                <Trash2Icon className="size-4" aria-hidden /><span className="md:sr-only">Delete</span>
              </Button>
            </Hint>
          </span>
        </div>
      )}
    </li>
  )
})
