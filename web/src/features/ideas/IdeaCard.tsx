import { memo } from 'react'
import { cn } from '@/lib/utils'
import type { Idea } from '@/lib/api/types'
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

interface Props { idea: Idea; showMaturity: boolean; highlight?: boolean }

/** One idea: title, tags, maturity, status, source and, for an In work idea, its ticket. The detail screen is a later ticket,
 *  so a card is not a link yet. Memoised and `content-visibility: auto`, so 200 cards stay cheap. */
export const IdeaCard = memo(function IdeaCard({ idea, showMaturity, highlight }: Props) {
  const status = STATUSES.find((s) => s.id === idea.status)?.label ?? idea.status
  const maturity = MATURITIES.find((m) => m.id === idea.maturity)?.label ?? idea.maturity
  return (
    <li
      data-testid="idea-card"
      data-idea-id={idea.id}
      data-maturity={idea.maturity}
      className={cn('rounded-lg border p-3 text-sm shadow-xs [contain-intrinsic-size:auto_112px] [content-visibility:auto]', TINT[idea.maturity], highlight && 'ring-2 ring-ring')}
    >
      <p className="text-base leading-snug font-medium break-words md:text-[0.95rem]">{idea.title}</p>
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
    </li>
  )
})
