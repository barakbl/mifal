import { memo } from 'react'
import { BaseEdge, EdgeLabelRenderer, getBezierPath, useViewportStore, type EdgeProps } from '@xyflow/react'
import { RotateCcw } from 'lucide-react'
import { cn } from '@/lib/utils'
import { OUTCOME_COLOR } from '../lib/node-meta'
import { useEditorStoreApi } from '../lib/context'
import { useCoarsePointer } from '../lib/hooks'
import { useEditorUi } from '../lib/ui-store'
import type { FlowEdge } from '../model/mapping'

/** Path for edges that run backwards (or loop onto the same node): swings below both handles. */
export function loopPath(sx: number, sy: number, tx: number, ty: number) {
  const lift = 56 + Math.min(80, Math.abs(sx - tx) * 0.08)
  const y = Math.max(sy, ty) + lift
  const mx = (sx + tx) / 2
  const out = 52
  const path =
    `M ${sx},${sy} C ${sx + out},${sy} ${sx + out},${y} ${mx},${y} ` +
    `C ${tx - out},${y} ${tx - out},${ty} ${tx},${ty}`
  return { path, labelX: mx, labelY: y }
}

const DIFF_STROKE = {
  added: 'var(--status-ok)',
  removed: 'var(--destructive)',
  changed: 'var(--status-warn)',
  moved: 'var(--status-warn)',
} as const

function OutcomeEdgeImpl({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data, selected }: EdgeProps<FlowEdge>) {
  const store = useEditorStoreApi()
  // chips are unreadable when zoomed out (node cards collapse at the same threshold)
  const zoom = useViewportStore((s) => s.transform[2])
  const zoomedOut = zoom < 0.5
  // a finger needs 44 px on the screen: on a touch screen a chip does not shrink with the canvas (it is 44 px tall at zoom 1)
  const coarse = useCoarsePointer()
  const keepSize = coarse && zoom < 1 ? Math.ceil(1000 / zoom) / 1000 : 1 // rounded up: never a hair under 44 px
  const edge = data!.edge
  const severity = data!.severity
  const diff = data!.diff
  const color = diff ? DIFF_STROKE[diff] : OUTCOME_COLOR[edge.outcome]
  const isBack = targetX <= sourceX

  let path: string
  let labelX: number
  let labelY: number
  if (isBack) {
    const l = loopPath(sourceX, sourceY, targetX, targetY)
    path = l.path
    labelX = l.labelX
    labelY = l.labelY
  } else {
    const [p, lx, ly] = getBezierPath({ sourceX, sourceY, sourcePosition, targetX, targetY, targetPosition, curvature: 0.35 })
    path = p
    labelX = lx
    labelY = ly
  }

  const showChip = !zoomedOut && (edge.outcome !== 'done' || !!edge.label || edge.max_retries != null)

  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        interactionWidth={28}
        style={{
          stroke: severity === 'error' ? 'var(--destructive)' : color,
          strokeDasharray: severity === 'error' || diff === 'removed' ? '5 4' : undefined,
          strokeWidth: diff && diff !== 'moved' ? 3 : selected ? 2.75 : 1.75,
          opacity: selected ? 1 : 0.9,
          // constant on-screen width, so edges stay visible when zoomed out
          vectorEffect: 'non-scaling-stroke',
        }}
      />
      {/* arrow head, always entering the target from the left */}
      <path
        d={`M ${targetX - 9},${targetY - 5} L ${targetX - 1},${targetY} L ${targetX - 9},${targetY + 5}`}
        fill="none"
        stroke={severity === 'error' ? 'var(--destructive)' : color}
        strokeWidth={selected ? 2.5 : 1.75}
        strokeLinecap="round"
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
        pointerEvents="none"
      />
      {showChip && (
        <EdgeLabelRenderer>
          <button
            type="button"
            data-testid={`edge-label-${id}`}
            data-outcome={edge.outcome}
            // the chip floats over the graph where its edge runs, over nodes and other edges: on purpose, like a card's menu button
            data-overlay-control
            onClick={(e) => {
              e.stopPropagation()
              store.getState().selectEdge(id)
              // mobile: show the edge in the inspector drawer (the flag is unused on desktop)
              useEditorUi.getState().set({ inspectorOpen: true })
            }}
            // above edges elevated by a selection (z 1000), so a chip is never shadowed by another edge's hit area
            style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)${keepSize === 1 ? '' : ` scale(${keepSize})`}`, zIndex: 1001 }}
            className={cn(
              'nodrag nopan pointer-events-auto absolute flex max-w-56 items-center gap-1.5 rounded-full border bg-card px-2 py-0.5 font-mono text-[10.5px] leading-4 shadow-sm outline-none',
              'focus-visible:ring-2 focus-visible:ring-ring',
              selected ? 'border-foreground/50 shadow-md' : 'border-border',
            )}
          >
            <span aria-hidden className="size-1.5 shrink-0 rounded-full" style={{ background: color }} />
            <span className="text-foreground">{edge.outcome}</span>
            {edge.label && <span className="truncate text-muted-foreground">{edge.label}</span>}
            {edge.max_retries != null && (
              <span className="flex shrink-0 items-center gap-0.5 text-muted-foreground">
                <RotateCcw className="size-2.5" aria-hidden />
                {edge.max_retries}
              </span>
            )}
          </button>
        </EdgeLabelRenderer>
      )}
    </>
  )
}

export const OutcomeEdge = memo(OutcomeEdgeImpl)
