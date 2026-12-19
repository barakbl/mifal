import { cn } from '@/lib/utils'
import { useIsMobile } from '@/hooks/use-mobile'
import { IdeaCard, type IdeaActions } from './IdeaCard'
import { activeGroup, type Group, type GroupBy } from './lib'

const DOT: Record<string, string> = {
  spark: 'bg-amber-400', shaping: 'bg-orange-400', ready: 'bg-emerald-500', in_work: 'bg-blue-500', closed: 'bg-zinc-400',
}

function Column({ group, by, highlight, actions }: { group: Group; by: GroupBy; highlight: number | null; actions?: IdeaActions }) {
  return (
    <section
      data-testid="idea-column"
      data-group={group.id}
      aria-label={group.label}
      className="flex min-h-0 flex-col rounded-xl border bg-muted/30 p-3"
    >
      <header className="mb-2 flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            {by === 'maturity' && <span aria-hidden className={cn('size-2.5 rounded-full', DOT[group.id])} />}
            {group.label}
          </h2>
          {group.hint && <p className="text-xs text-muted-foreground">{group.hint}</p>}
        </div>
        <span data-testid="column-count" className="rounded-full border bg-background px-2 text-xs leading-5 tabular-nums">{group.ideas.length}</span>
      </header>
      {group.ideas.length === 0 ? (
        <p className="rounded-lg border border-dashed p-4 text-center text-sm text-muted-foreground">Nothing here yet</p>
      ) : (
        <ul className="flex min-h-0 flex-1 flex-col gap-2 md:overflow-y-auto md:pr-0.5">
          {group.ideas.map((i) => <IdeaCard key={i.id} idea={i} showMaturity={by !== 'maturity'} highlight={i.id === highlight} actions={actions} />)}
        </ul>
      )}
    </section>
  )
}

interface Props { groups: Group[]; by: GroupBy; picked: string | null; onPick: (id: string) => void; highlight: number | null; actions?: IdeaActions }

/** Desktop: one column per group, each scrolling inside the page. Phone: group tabs with counts and the cards of the
 *  active tab (the picked one while it has ideas, else the first group that has some). */
export function Board({ groups, by, picked, onPick, highlight, actions }: Props) {
  const isMobile = useIsMobile()
  if (isMobile) {
    const active = activeGroup(groups, picked)
    const group = groups.find((g) => g.id === active)
    return (
      <div className="flex flex-col gap-3">
        <div role="tablist" aria-label="Groups" className="flex flex-wrap gap-2">
          {groups.map((g) => (
            <button
              key={g.id}
              type="button"
              role="tab"
              aria-selected={g.id === active}
              data-testid={`tab-${g.id || 'none'}`}
              onClick={() => onPick(g.id)}
              className="inline-flex h-11 min-w-[5.5rem] flex-1 items-center justify-center gap-1.5 rounded-full border bg-background px-3 text-sm outline-offset-2 aria-selected:border-foreground aria-selected:bg-foreground aria-selected:font-medium aria-selected:text-background"
            >
              {g.label}<span className="tabular-nums opacity-70">{g.ideas.length}</span>
            </button>
          ))}
        </div>
        {group && <Column group={group} by={by} highlight={highlight} actions={actions} />}
      </div>
    )
  }
  return (
    <div
      data-testid="idea-board"
      className="grid h-[calc(100dvh-20rem)] min-h-[22rem] grid-flow-col auto-cols-[minmax(15rem,1fr)] gap-3 overflow-x-auto"
    >
      {groups.map((g) => <Column key={g.id} group={g} by={by} highlight={highlight} actions={actions} />)}
    </div>
  )
}
