import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { HandIcon, PlusIcon } from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { busyCount } from '@/features/workflows/hooks'
import { openNewWorkflow } from '@/features/workflows/NewWorkflowDialog'
import type { WorkflowSummary, WorkflowType } from '@/lib/api/types'
import { useRepoId, workflowBoardPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { WorkflowTypeIcon } from '@/lib/workflow-style'

// The board is keyed by workflow, so a tab switch remounts the strip: the focused tab is handed over through here.
let pendingFocus: string | null = null

/**
 * One tab per active workflow (type icon, name, Ready + running count) and a "+" for a new workflow.
 * Left/Right (and Home/End) move between tabs and open that board; the row scrolls sideways with fade edges.
 */
export function WorkflowTabs({ workflows, current, types }: {
  workflows: WorkflowSummary[]
  /** the workflow id in the URL (may not be among `workflows` when it is inactive or unknown) */
  current: string
  types: Map<string, WorkflowType>
}) {
  const repo = useRepoId()
  const navigate = useNavigate()
  const scroller = useRef<HTMLDivElement>(null)
  const [edges, setEdges] = useState({ left: false, right: false })

  const measure = useCallback(() => {
    const el = scroller.current
    if (!el) return
    const left = el.scrollLeft > 2
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 2
    setEdges((e) => (e.left === left && e.right === right ? e : { left, right }))
  }, [])

  useEffect(() => {
    measure()
    const el = scroller.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [measure, workflows])

  // keyboard navigation: the new strip takes focus on the tab that was just opened
  useEffect(() => {
    if (pendingFocus && pendingFocus === current) {
      scroller.current?.querySelector<HTMLElement>(`[data-workflow="${current}"]`)?.focus()
    }
    pendingFocus = null
  }, [current])

  // keep the selected tab in view
  useEffect(() => {
    scroller.current?.querySelector<HTMLElement>('[aria-selected="true"]')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [current, workflows.length])

  const ids = workflows.map((w) => w.meta.id)
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const at = ids.indexOf(document.activeElement?.getAttribute('data-workflow') ?? current)
    let next = -1
    if (e.key === 'ArrowRight') next = at < 0 ? 0 : (at + 1) % ids.length
    else if (e.key === 'ArrowLeft') next = at < 0 ? ids.length - 1 : (at - 1 + ids.length) % ids.length
    else if (e.key === 'Home') next = 0
    else if (e.key === 'End') next = ids.length - 1
    if (next < 0 || ids.length === 0) return
    e.preventDefault()
    const id = ids[next]
    pendingFocus = id
    navigate(workflowBoardPath(repo, id))
  }

  const selectedKnown = ids.includes(current)
  return (
    <div className="flex min-w-0 items-center gap-1" data-testid="workflow-tabs">
      <div className="relative min-w-0 flex-1">
        <div
          ref={scroller}
          role="tablist"
          aria-label="Workflows"
          onKeyDown={onKeyDown}
          onScroll={measure}
          className="flex h-10 items-stretch gap-0.5 overflow-x-auto overscroll-x-contain border-b [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {workflows.map((w, i) => {
            const selected = w.meta.id === current
            const n = busyCount(w)
            const waiting = w.counts?.review ?? 0
            return (
              <Link
                key={w.meta.id}
                to={workflowBoardPath(repo, w.meta.id)}
                role="tab"
                aria-selected={selected}
                aria-label={[w.meta.name, n > 0 ? `${n} ready or running` : null, waiting > 0 ? `${waiting} waiting for you` : null].filter(Boolean).join(', ')}
                // roving tabindex: the selected tab (or the first one when none is) is the Tab stop
                tabIndex={selected || (!selectedKnown && i === 0) ? 0 : -1}
                data-workflow={w.meta.id}
                data-testid={`workflow-tab-${w.meta.id}`}
                title={w.meta.description}
                className={cn(
                  'relative inline-flex shrink-0 items-center gap-2 rounded-t-md px-3 text-sm font-medium whitespace-nowrap outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset max-md:min-h-11',
                  selected ? 'text-foreground' : 'text-muted-foreground hover:bg-muted/60 hover:text-foreground',
                )}
              >
                <WorkflowTypeIcon type={types.get(w.meta.type)} />
                <span className="max-w-40 truncate max-md:max-w-32">{w.meta.name}</span>
                {n > 0 && (
                  <span
                    aria-hidden
                    data-testid={`workflow-tab-count-${w.meta.id}`}
                    className="inline-flex h-4.5 min-w-4.5 items-center justify-center rounded-full bg-status-active/12 px-1.5 text-[11px] leading-none font-semibold text-status-active tabular-nums"
                  >
                    {n}
                  </span>
                )}
                {waiting > 0 && (
                  <span
                    aria-hidden
                    data-testid={`workflow-tab-review-${w.meta.id}`}
                    title={`${waiting} waiting for you`}
                    className="inline-flex h-4.5 min-w-4.5 items-center justify-center gap-0.5 rounded-full bg-brand/12 px-1.5 text-[11px] leading-none font-semibold text-brand tabular-nums"
                  >
                    <HandIcon className="size-2.5" />{waiting}
                  </span>
                )}
                {selected && <span aria-hidden className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-brand" />}
              </Link>
            )
          })}
        </div>
        <span aria-hidden className={cn('pointer-events-none absolute inset-y-0 left-0 w-6 bg-gradient-to-r from-background to-transparent transition-opacity', edges.left ? 'opacity-100' : 'opacity-0')} />
        <span aria-hidden className={cn('pointer-events-none absolute inset-y-0 right-0 w-6 bg-gradient-to-l from-background to-transparent transition-opacity', edges.right ? 'opacity-100' : 'opacity-0')} />
      </div>
      <button
        type="button"
        data-testid="new-workflow-tab"
        aria-label="New workflow"
        title="New workflow"
        onClick={() => openNewWorkflow()}
        className="mb-px inline-flex size-9 shrink-0 items-center justify-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring max-md:size-11"
      >
        <PlusIcon className="size-4" aria-hidden />
      </button>
    </div>
  )
}
