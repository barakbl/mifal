import { useState, type CSSProperties, type ReactNode, type RefObject } from 'react'
import { DndContext, DragOverlay, MouseSensor, pointerWithin, rectIntersection, TouchSensor, useSensor, useSensors, type CollisionDetection, type DragEndEvent } from '@dnd-kit/core'
import { cn } from '@/lib/utils'
import { useIsMobile } from '@/hooks/use-mobile'
import type { Idea, IdeaMaturity } from '@/lib/api/types'
import { Column } from './Column'
import { NoteFace } from './Note'
import { activeGroup, noteColor, tilt, type Group, type GroupBy } from './lib'
import { useRefocus } from './useMove'

const collision: CollisionDetection = (args) => {
  const hits = pointerWithin(args)
  return hits.length ? hits : rectIntersection(args)
}

interface Props {
  groups: Group[]
  by: GroupBy
  q: string
  picked: string | null
  onPick: (id: string) => void
  highlight: number | null
  onOpen: (idea: Idea) => void
  onMove: (idea: Idea, to: IdeaMaturity) => void
  onStep: (idea: Idea, dir: -1 | 1) => void
  announcement: string
  refocus: RefObject<number | null>
  /** the empty board: a ghost note in Spark and a line in Closed */
  empty?: boolean
  ghost?: ReactNode
}

/** Desktop: one column per group side by side. Phone: tabs with counts and the notes of the open one. Grouped by
 *  maturity a note can be dragged to another column (the column lights up); the other groupings only show. */
export function Board({ groups, by, q, picked, onPick, highlight, onOpen, onMove, onStep, announcement, refocus, empty, ghost }: Props) {
  const mobile = useIsMobile()
  const canDrag = by === 'maturity' && !mobile
  const [dragging, setDragging] = useState<Idea | null>(null)
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 220, tolerance: 8 } }),
  )
  useRefocus(refocus, groups)

  const onEnd = (e: DragEndEvent) => {
    setDragging(null)
    const idea = groups.flatMap((g) => g.ideas).find((i) => i.id === e.active.id)
    if (idea && e.over) onMove(idea, e.over.id as IdeaMaturity)
  }
  const column = (g: Group) => (
    <Column
      key={g.id} group={g} by={by} q={q} canDrag={canDrag} highlight={highlight} mobile={mobile} onOpen={onOpen} onStep={onStep}
      ghost={empty && g.id === 'spark' ? ghost : undefined}
      empty={empty ? (g.id === 'closed' ? 'Closed ideas stay searchable' : '') : undefined}
    />
  )
  const live = <p role="status" aria-live="polite" data-testid="move-announcer" className="sr-only">{announcement}</p>

  let content: ReactNode
  if (mobile) {
    const active = activeGroup(groups, picked)
    const group = groups.find((g) => g.id === active)
    content = (
      <div className="flex flex-col gap-3">
        {!empty && (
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
        )}
        <div className="flex flex-col gap-3">{empty ? groups.map(column) : group && column(group)}</div>
      </div>
    )
  } else {
    content = (
      <div
        data-testid="idea-board"
        className={cn('grid items-start gap-4', by === 'tag' ? 'grid-flow-col auto-cols-[minmax(15rem,1fr)] overflow-x-auto' : groups.length === 4 ? 'grid-cols-4' : 'grid-cols-5')}
      >
        {groups.map(column)}
      </div>
    )
  }
  return (
    <DndContext sensors={sensors} collisionDetection={collision} onDragStart={(e) => setDragging(groups.flatMap((g) => g.ideas).find((i) => i.id === e.active.id) ?? null)} onDragEnd={onEnd} onDragCancel={() => setDragging(null)}>
      {live}
      {content}
      <DragOverlay dropAnimation={null}>
        {dragging && (
          <div data-color={noteColor(dragging.tags)} style={{ '--tilt': `${tilt(dragging.id)}deg` } as CSSProperties} className="note paper note-overlay">
            <NoteFace idea={dragging} q={q} />
          </div>
        )}
      </DragOverlay>
    </DndContext>
  )
}
