import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Board, BoardCard, BoardColumn } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { BoardColumnView, columnLook } from './BoardColumn'
import { applyBacklogFilter, type BacklogFilter } from './lib'

/**
 * One column at a time on small screens. A native scroll-snap row holds every column as a full-width panel
 * (robust swiping on touch, no custom gesture code); the chip row above mirrors and drives it.
 */
export function MobileBoard({
  board, byColumn, filter, onFilter,
}: {
  board: Board
  byColumn: Map<string, BoardCard[]>
  filter: BacklogFilter
  onFilter: (f: BacklogFilter) => void
}) {
  const scroller = useRef<HTMLDivElement>(null)
  const chipRefs = useRef<(HTMLButtonElement | null)[]>([])
  const [active, setActive] = useState(0)
  const columnsById = useMemo(() => new Map(board.columns.map((c) => [c.id, c])), [board.columns])
  const settle = useRef<number | undefined>(undefined)

  const onScroll = useCallback(() => {
    const el = scroller.current
    if (!el || el.clientWidth === 0) return
    const idx = Math.round(el.scrollLeft / el.clientWidth)
    setActive((cur) => (cur === idx ? cur : idx))
  }, [])

  const go = (idx: number) => {
    const el = scroller.current
    if (!el) return
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    el.scrollTo({ left: idx * el.clientWidth, behavior: reduce ? 'auto' : 'smooth' })
    setActive(idx)
  }

  // keep the active chip in view in the chip row
  useEffect(() => {
    chipRefs.current[active]?.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'smooth' })
  }, [active])
  useEffect(() => () => window.clearTimeout(settle.current), [])

  // keep the active panel aligned on resize / rotation
  useEffect(() => {
    const el = scroller.current
    if (!el) return
    const ro = new ResizeObserver(() => el.scrollTo({ left: active * el.clientWidth, behavior: 'auto' }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [active])

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-testid="mobile-board">
      <div
        role="tablist"
        aria-label="Board columns"
        className="-mx-4 flex shrink-0 gap-1.5 overflow-x-auto px-4 pb-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
      >
        {board.columns.map((c: BoardColumn, i) => {
          const look = columnLook(c)
          const Icon = look.icon
          const on = i === active
          return (
            <button
              key={c.id}
              ref={(el) => { chipRefs.current[i] = el }}
              role="tab"
              type="button"
              aria-selected={on}
              data-testid={`chip-${c.id}`}
              onClick={() => go(i)}
              className={cn(
                'inline-flex h-11 shrink-0 items-center gap-1.5 rounded-full px-3.5 text-sm font-medium whitespace-nowrap ring-1 ring-inset transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring',
                on ? cn(look.tile, 'ring-current/30') : 'text-muted-foreground ring-border active:bg-muted',
              )}
            >
              <Icon className="size-4" aria-hidden />
              {c.title}
              <span className={cn('rounded-full px-1.5 text-xs tabular-nums', on ? 'bg-background/70' : 'bg-muted')}>{c.count}</span>
            </button>
          )
        })}
      </div>

      <div
        ref={scroller}
        onScroll={onScroll}
        className="-mx-4 flex min-h-0 flex-1 snap-x snap-mandatory overflow-x-auto overscroll-x-contain [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
      >
        {board.columns.map((c, i) => {
          const all = byColumn.get(c.id) ?? []
          const cards = c.kind === 'backlog' ? applyBacklogFilter(all, filter) : all
          return (
            <div
              key={c.id}
              role="tabpanel"
              aria-hidden={i !== active}
              inert={i !== active ? true : undefined}
              className="flex h-full w-full shrink-0 snap-center snap-always px-4 pb-3"
            >
              <BoardColumnView
                column={c}
                cards={cards}
                allCards={all}
                total={all.length}
                columnsById={columnsById}
                filter={c.kind === 'backlog' ? filter : undefined}
                onFilter={c.kind === 'backlog' ? onFilter : undefined}
                className="w-full"
              />
            </div>
          )
        })}
      </div>
    </div>
  )
}
