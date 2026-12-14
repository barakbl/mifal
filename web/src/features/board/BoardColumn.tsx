import { Hint } from '@/components/hint'
import { useAutoFocus } from '@/hooks/use-mobile'
import { createContext, memo, useContext, useMemo, useState } from 'react'
import { useDraggable, useDroppable } from '@dnd-kit/core'
import {
  BanIcon, CircleCheckIcon, CircleXIcon, FilterIcon, FlaskConicalIcon, InboxIcon, MergeIcon, RocketIcon, SearchIcon, ShieldCheckIcon, ZapIcon, XIcon, type LucideIcon,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { NODE_META } from '@/features/editor/lib/node-meta'
import type { Board, BoardCard, BoardColumn as ColumnT } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { IssueCardView } from './IssueCard'
import { useBoardCtx } from './context'
import { canDropOn, dropRefusal, filterActiveCount, filterOptions, isDraggable, MERGE_GROUP_TITLE, type BacklogFilter } from './lib'

// ---- drag state shared with columns (changes while dragging, so it is a separate context) ----------------------
export interface DragState {
  board: Board | null
  active: BoardCard | null
  /** where a drop would insert (Ready ordering): column id + the card it goes before (null = end) */
  hint: { column: string; before: number | null } | null
}
export const DragCtx = createContext<DragState>({ board: null, active: null, hint: null })

// ---- column look ---------------------------------------------------------------------------------------------
export interface ColumnLook { icon: LucideIcon; text: string; stripe: string; chip: string; tile: string }

export function columnLook(c: Pick<ColumnT, 'kind' | 'node_type'>): ColumnLook {
  switch (c.kind) {
    case 'backlog': return { icon: InboxIcon, text: 'text-muted-foreground', stripe: 'bg-muted-foreground/40', chip: 'bg-muted-foreground', tile: 'bg-foreground/10 text-foreground' }
    case 'ready': return { icon: ZapIcon, text: 'text-status-idle', stripe: 'bg-status-idle', chip: 'bg-status-idle', tile: 'bg-status-idle/15 text-status-idle' }
    case 'done': return { icon: CircleCheckIcon, text: 'text-status-ok-text', stripe: 'bg-status-ok', chip: 'bg-status-ok', tile: 'bg-status-ok/15 text-status-ok-text' }
    case 'sandbox': return { icon: FlaskConicalIcon, text: 'text-node-prod', stripe: 'bg-node-prod', chip: 'bg-node-prod', tile: 'bg-node-prod/15 text-node-prod' }
    case 'deploying': return { icon: RocketIcon, text: 'text-node-prod', stripe: 'bg-node-prod', chip: 'bg-node-prod', tile: 'bg-node-prod/15 text-node-prod' }
    case 'verifying': return { icon: ShieldCheckIcon, text: 'text-node-prod', stripe: 'bg-node-prod', chip: 'bg-node-prod', tile: 'bg-node-prod/15 text-node-prod' }
    case 'verified': return { icon: CircleCheckIcon, text: 'text-status-ok-text', stripe: 'bg-status-ok', chip: 'bg-status-ok', tile: 'bg-status-ok/15 text-status-ok-text' }
    case 'failed': return { icon: CircleXIcon, text: 'text-status-fail-text', stripe: 'bg-status-fail', chip: 'bg-status-fail', tile: 'bg-status-fail/15 text-status-fail-text' }
    case 'review': return { icon: NODE_META.review.icon, text: NODE_META.review.text, stripe: NODE_META.review.stripe, chip: NODE_META.review.stripe, tile: NODE_META.review.tile }
    case 'group': return { icon: MergeIcon, text: NODE_META.join.text, stripe: NODE_META.join.stripe, chip: NODE_META.join.stripe, tile: NODE_META.join.tile }
    default: {
      const m = NODE_META[c.node_type ?? 'agent']
      return { icon: m.icon, text: m.text, stripe: m.stripe, chip: m.stripe, tile: m.tile }
    }
  }
}

const EMPTY: Record<ColumnT['kind'], { title: string; body: string }> = {
  backlog: { title: 'Backlog is empty', body: 'New GitHub issues appear here after the next sync.' },
  ready: { title: 'Nothing queued', body: 'Drag issues here or use “Send to Ready”.' },
  node: { title: 'No issues here', body: 'Issues show up while the workflow works on them.' },
  group: { title: 'No issues here', body: 'Issues show up while the workflow works on them.' },
  review: { title: 'Nothing waiting for you', body: 'Runs that need an answer or a check land here.' },
  done: { title: 'Nothing delivered yet', body: 'Issues with an open pull request land here.' },
  sandbox: { title: 'Nothing in the sandbox', body: 'Merged tasks are smoke-tested in a sandbox before they are deployed.' },
  deploying: { title: 'Nothing deploying', body: 'Merged tasks land here while their release goes out, or wait for your approval.' },
  verifying: { title: 'Nothing being verified', body: 'Tasks show here while the smoke tests run against prod.' },
  verified: { title: 'Nothing verified yet', body: 'Tasks are Done once their release passed the smoke tests.' },
  failed: { title: 'No failures', body: 'Failed and cancelled runs show up here.' },
}

export function ColumnEmpty({ kind, filtered, onClear }: { kind: ColumnT['kind']; filtered?: boolean; onClear?: () => void }) {
  const e = filtered ? { title: 'No matches', body: 'No issues match the current search or filters.' } : EMPTY[kind]
  return (
    <div className="flex flex-col items-center gap-1 rounded-lg border border-dashed px-4 py-8 text-center" data-testid={`empty-${kind}`}>
      <p className="text-sm font-medium text-foreground/80">{e.title}</p>
      <p className="max-w-[22ch] text-xs text-balance text-muted-foreground">{e.body}</p>
      {filtered && onClear && (
        <Button variant="ghost" size="sm" className="mt-2" onClick={onClear}>Clear filters</Button>
      )}
    </div>
  )
}

// ---- cards -------------------------------------------------------------------------------------------------------
export const DraggableCard = memo(function DraggableCard({ card, column }: { card: BoardCard; column: ColumnT | undefined }) {
  const ctx = useBoardCtx()
  const canDrag = ctx.dnd && isDraggable(column, card)
  const drag = useDraggable({ id: `card:${card.number}`, data: { type: 'card', number: card.number }, disabled: !canDrag })
  const drop = useDroppable({ id: `over:${card.number}`, data: { type: 'over', number: card.number }, disabled: !ctx.dnd })
  const ref = (el: HTMLDivElement | null) => {
    drag.setNodeRef(el)
    drop.setNodeRef(el)
  }
  return (
    <IssueCardView
      card={card}
      column={column}
      dragging={drag.isDragging}
      dragRef={ref}
      dragProps={canDrag ? { ...drag.attributes, ...drag.listeners } : undefined}
    />
  )
})

/** A card with no group yet (its PR was not checked) waits like one that can't merge. */
const groupOf = (c: BoardCard): NonNullable<BoardCard['merge_group']> => c.merge_group ?? 'blocked'

/** The Merge column titles its groups once it has more than the line: "Queued", "Can't merge yet", "Merged". */
function showGroupHeader(cards: BoardCard[], i: number): boolean {
  const group = groupOf(cards[i])
  return i === 0 ? cards.some((c) => groupOf(c) !== group) : groupOf(cards[i - 1]) !== group
}

/** A real heading, so a screen reader can jump between the groups; the cards after it belong to it. */
function GroupHeader({ group, first }: { group: NonNullable<BoardCard['merge_group']>; first: boolean }) {
  return (
    <h3 data-testid={`merge-group-${group}`} className={cn('px-1 text-[11px] font-medium tracking-wide text-muted-foreground uppercase', !first && 'pt-1')}>
      {MERGE_GROUP_TITLE[group]}
    </h3>
  )
}

function DropLine() {
  return <div aria-hidden className="-my-1 h-0.5 rounded-full bg-brand shadow-[0_0_0_2px_color-mix(in_oklch,var(--brand)_20%,transparent)]" />
}

// ---- backlog search + filters -------------------------------------------------------------------------------------
function BacklogControls({ cards, filter, onChange, searching, onToggleSearch }: { cards: BoardCard[]; filter: BacklogFilter; onChange: (f: BacklogFilter) => void; searching: boolean; onToggleSearch: () => void }) {
  const opts = useMemo(() => filterOptions(cards), [cards])
  const active = filterActiveCount(filter)
  const toggle = (key: 'labels' | 'assignees', v: string) =>
    onChange({ ...filter, [key]: filter[key].includes(v) ? filter[key].filter((x) => x !== v) : [...filter[key], v] })
  return (
    <>
      <Button
        variant={searching || filter.query ? 'secondary' : 'ghost'}
        size="icon-sm"
        aria-label="Search backlog"
        aria-pressed={searching}
        data-testid="backlog-search-toggle"
        className="max-md:size-9"
        onClick={() => {
          if (searching) onChange({ ...filter, query: '' })
          onToggleSearch()
        }}
      >
        <SearchIcon />
      </Button>
      <Popover>
        <PopoverTrigger
          render={
            <Button variant={active ? 'secondary' : 'ghost'} size="icon-sm" aria-label={active ? `Filters (${active} active)` : 'Filters'} data-testid="backlog-filter" className="relative max-md:size-9" />
          }
        >
          <FilterIcon />
          {active > 0 && (
            <span className="absolute -top-1 -right-1 grid size-4 place-items-center rounded-full bg-brand text-[10px] font-semibold text-brand-foreground">{active}</span>
          )}
        </PopoverTrigger>
        <PopoverContent align="end" className="w-72 max-w-[calc(100vw-1.5rem)] gap-3 p-3">
          {opts.labels.length === 0 && opts.assignees.length === 0 && (
            <p className="text-sm text-muted-foreground">No labels or assignees to filter by yet.</p>
          )}
          {opts.labels.length > 0 && (
            <fieldset>
              <legend className="mb-1.5 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">Labels</legend>
              <div className="flex flex-wrap gap-1.5">
                {opts.labels.map((l) => (
                  <button key={l} type="button" aria-pressed={filter.labels.includes(l)} onClick={() => toggle('labels', l)}
                    className={cn('rounded-full px-2.5 py-1 text-xs ring-1 ring-inset transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-9', filter.labels.includes(l) ? 'bg-brand/10 text-brand ring-brand/40' : 'text-muted-foreground ring-border hover:bg-muted')}>
                    {l}
                  </button>
                ))}
              </div>
            </fieldset>
          )}
          {opts.assignees.length > 0 && (
            <fieldset>
              <legend className="mb-1.5 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">Assignee</legend>
              <div className="flex flex-wrap gap-1.5">
                {opts.assignees.map((a) => (
                  <button key={a} type="button" aria-pressed={filter.assignees.includes(a)} onClick={() => toggle('assignees', a)}
                    className={cn('rounded-full px-2.5 py-1 text-xs ring-1 ring-inset transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-9', filter.assignees.includes(a) ? 'bg-brand/10 text-brand ring-brand/40' : 'text-muted-foreground ring-border hover:bg-muted')}>
                    @{a}
                  </button>
                ))}
              </div>
            </fieldset>
          )}
          {active > 0 && (
            <Button variant="ghost" size="sm" className="self-start" onClick={() => onChange({ ...filter, labels: [], assignees: [] })}>
              <XIcon /> Clear filters
            </Button>
          )}
        </PopoverContent>
      </Popover>
    </>
  )
}

// ---- the column --------------------------------------------------------------------------------------------------
export const BoardColumnView = memo(function BoardColumnView({
  column, cards, allCards, total, columnsById, filter, onFilter, className,
}: {
  column: ColumnT
  cards: BoardCard[]
  /** unfiltered cards (Backlog: source of the filter options) */
  allCards?: BoardCard[]
  /** unfiltered card count (shown in the header) */
  total: number
  columnsById: Map<string, ColumnT>
  filter?: BacklogFilter
  onFilter?: (f: BacklogFilter) => void
  className?: string
}) {
  const ctx = useBoardCtx()
  const drag = useContext(DragCtx)
  const look = columnLook(column)
  const Icon = look.icon
  const { setNodeRef, isOver } = useDroppable({ id: `col:${column.id}`, data: { type: 'column', id: column.id }, disabled: !ctx.dnd })
  const dragging = drag.active !== null && drag.board !== null
  // Backlog is never a target (Return to backlog is a card action): it shows no highlight and no hint while dragging
  const allowed = dragging && column.kind !== 'backlog' ? canDropOn(drag.board!, drag.active!, column) : null
  const refusal = allowed === false ? dropRefusal(drag.board!, drag.active!, column) : null
  const hover = isOver || drag.hint?.column === column.id
  const isBacklog = column.kind === 'backlog'
  const filtered = isBacklog && !!filter && (filter.query !== '' || filterActiveCount(filter) > 0)
  const backlogAll = allCards ?? cards
  const [searchOpen, setSearchOpen] = useState(false)

  return (
    <section
      ref={setNodeRef}
      aria-label={`${column.title}, ${total} ${total === 1 ? 'issue' : 'issues'}`}
      data-testid={`column-${column.id}`}
      data-drop={allowed === null ? undefined : allowed ? 'allowed' : 'blocked'}
      className={cn(
        'relative flex min-h-0 flex-col overflow-hidden rounded-xl border bg-muted/40 transition-[background-color,box-shadow,border-color] duration-150',
        allowed === true && 'border-dashed border-brand/40',
        allowed === true && hover && 'bg-brand/8 ring-2 ring-brand/50',
        allowed === false && 'opacity-60',
        allowed === false && isOver && 'cursor-not-allowed bg-destructive/8 opacity-100 ring-2 ring-destructive/40',
        className,
      )}
    >
      <span aria-hidden className={cn('h-0.5 w-full shrink-0', look.stripe)} />
      <header className="flex shrink-0 items-center gap-2 px-3 py-2">
        <Icon className={cn('size-4 shrink-0', look.text)} aria-hidden />
        <h2 className="min-w-0 flex-1 truncate text-[13px] font-semibold tracking-tight"><Hint className="block min-w-0 truncate" text={column.title}>{column.title}</Hint></h2>
        <span className="rounded-full bg-background px-1.5 text-xs font-medium text-muted-foreground tabular-nums ring-1 ring-border" data-testid={`count-${column.id}`}>
          {filtered ? `${cards.length}/${total}` : total}
        </span>
        {isBacklog && filter && onFilter && <BacklogControls cards={backlogAll} filter={filter} onChange={onFilter} searching={searchOpen || filter.query !== ''} onToggleSearch={() => setSearchOpen((o) => !o)} />}
      </header>
      {isBacklog && filter && onFilter && (searchOpen || filter.query !== '') && (
        <BacklogSearch filter={filter} onChange={onFilter} />
      )}

      <div className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain px-2 pb-2" data-testid={`list-${column.id}`} data-autoscroll="y">
        {cards.length === 0 ? (
          <ColumnEmpty kind={column.kind} filtered={filtered} onClear={onFilter ? () => onFilter({ query: '', labels: [], assignees: [] }) : undefined} />
        ) : (
          <ol className="flex flex-col gap-2">
            {cards.map((c, i) => (
              <li key={c.number} className="contents">
                {column.kind === 'done' && showGroupHeader(cards, i) && (
                  <GroupHeader group={groupOf(c)} first={i === 0} />
                )}
                {drag.hint?.column === column.id && drag.hint.before === c.number && <DropLine />}
                <DraggableCard card={c} column={columnsById.get(c.column)} />
              </li>
            ))}
            {drag.hint?.column === column.id && drag.hint.before === null && <DropLine />}
          </ol>
        )}
        {drag.hint?.column === column.id && cards.length === 0 && <div className="pt-2"><DropLine /></div>}
      </div>

      {allowed === false && isOver && (
        <div role="status" data-testid={`refusal-${column.id}`} className="pointer-events-none absolute inset-x-2 bottom-3 flex justify-center">
          <span className="inline-flex max-w-full items-center gap-1.5 rounded-xl bg-destructive px-2.5 py-1 text-center text-xs font-medium text-white shadow">
            <BanIcon className="size-3.5" /> {refusal ?? 'Can’t drop here'}
          </span>
        </div>
      )}
    </section>
  )
})

/** Query input row under the Backlog header (shown once the search toggle is on or a query exists). */
function BacklogSearch({ filter, onChange }: { filter: BacklogFilter; onChange: (f: BacklogFilter) => void }) {
  const autoFocusOk = useAutoFocus()
  return (
    <div className="px-2 pb-2">
      <Input
        type="search"
        autoFocus={autoFocusOk && (filter.query === '')}
        value={filter.query}
        onChange={(e) => onChange({ ...filter, query: e.target.value })}
        placeholder="Search title or #number"
        aria-label="Search backlog"
        data-testid="backlog-search"
        className="h-8 bg-background max-md:h-11"
      />
    </div>
  )
}
