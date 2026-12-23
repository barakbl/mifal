import { useState, type ReactNode } from 'react'
import { useDroppable } from '@dnd-kit/core'
import { cn } from '@/lib/utils'
import type { Idea } from '@/lib/api/types'
import { Note } from './Note'
import { NOTES_PER_COLUMN, type Group, type GroupBy } from './lib'

export const DOT: Record<string, string> = {
  spark: 'bg-amber-400', shaping: 'bg-orange-400', ready: 'bg-emerald-500', in_work: 'bg-blue-500', closed: 'bg-zinc-400',
  active: 'bg-blue-500', needs_you: 'bg-orange-400', parked: 'bg-zinc-400',
}

interface Props {
  group: Group
  by: GroupBy
  q: string
  canDrag: boolean
  highlight: number | null
  mobile: boolean
  onOpen: (idea: Idea) => void
  onStep: (idea: Idea, dir: -1 | 1) => void
  onShred: (idea: Idea) => void
  /** what an empty column says when nothing can be dropped there (the empty board: "Closed ideas stay searchable") */
  empty?: ReactNode
  /** the ghost note of an empty Spark column */
  ghost?: ReactNode
}

/** One column: dot, name, count, hint, and its notes (420 px to 72vh high, then it scrolls; "Show N more" after 40). */
export function Column({ group, by, q, canDrag, highlight, mobile, onOpen, onStep, onShred, empty, ghost }: Props) {
  const { setNodeRef, isOver } = useDroppable({ id: group.id, disabled: !canDrag })
  const [limit, setLimit] = useState(NOTES_PER_COLUMN)
  const shown = group.ideas.slice(0, limit)
  const rest = group.ideas.length - shown.length
  return (
    <section
      ref={setNodeRef}
      data-testid="idea-column"
      data-group={group.id}
      data-over={(isOver && canDrag) || undefined}
      aria-label={group.label}
      className={cn('idea-col flex min-h-0 flex-col rounded-xl border bg-muted/30 p-3 transition-colors', !mobile && 'min-h-[420px]')}
    >
      <header className="mb-3 flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            {(by === 'maturity' || by === 'status') && <span aria-hidden className={cn('size-2.5 rounded-full', DOT[group.id])} />}
            {group.label}
          </h2>
          {group.hint && <p className="text-xs text-muted-foreground">{group.hint}</p>}
        </div>
        <span data-testid="column-count" className="rounded-full border bg-background px-2 text-xs leading-5 tabular-nums">{group.ideas.length}</span>
      </header>
      <div className={cn('flex min-h-0 flex-1 flex-col gap-4 pt-3', !mobile && 'max-h-[72vh] overflow-x-hidden overflow-y-auto px-1 pb-1')}>
        {ghost}
        {group.ideas.length === 0 && !ghost ? (
          <div data-testid="column-empty" className="flex flex-1 items-center justify-center rounded-lg border border-dashed p-4 text-center text-sm text-muted-foreground">
            {empty ?? (canDrag ? 'Drop a note here' : 'Nothing here')}
          </div>
        ) : (
          <ul className="flex flex-col gap-4">
            {shown.map((i) => <Note key={i.id} idea={i} q={q} canDrag={canDrag} isNew={i.id === highlight} onOpen={onOpen} onStep={onStep} onShred={onShred} />)}
          </ul>
        )}
        {rest > 0 && (
          <button type="button" data-testid="show-more" onClick={() => setLimit((l) => l + NOTES_PER_COLUMN)} className="inline-flex h-11 shrink-0 items-center justify-center rounded-lg border bg-background px-3 text-sm font-medium hover:bg-muted md:h-9">
            Show {rest} more
          </button>
        )}
      </div>
    </section>
  )
}
