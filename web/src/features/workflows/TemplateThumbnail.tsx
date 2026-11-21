// A tiny static picture of a workflow graph for template cards: rounded rects by node type, straight edges.
// Pure SVG (no xyflow); colours come from currentColor and theme-aware Tailwind classes.
import type { WorkflowGraph, WorkflowNode } from '@/lib/api/types'
import { cn } from '@/lib/utils'

export const THUMB_W = 160
export const THUMB_H = 64
const PAD = 6
const NODE_W = 18
const NODE_H = 9

export interface ThumbNode { id: string; type: WorkflowNode['type']; x: number; y: number; w: number; h: number }
export interface ThumbEdge { id: string; x1: number; y1: number; x2: number; y2: number }
export interface ThumbLayout { nodes: ThumbNode[]; edges: ThumbEdge[] }

/** Scales node positions into the box (uniform scale, centred). Empty and single-node graphs are handled. */
export function layoutThumbnail(graph: Pick<WorkflowGraph, 'nodes' | 'edges'>, width = THUMB_W, height = THUMB_H): ThumbLayout {
  const src = graph.nodes ?? []
  if (src.length === 0) return { nodes: [], edges: [] }
  const xs = src.map((n) => n.position.x)
  const ys = src.map((n) => n.position.y)
  const minX = Math.min(...xs), maxX = Math.max(...xs)
  const minY = Math.min(...ys), maxY = Math.max(...ys)
  const rangeX = maxX - minX
  const rangeY = maxY - minY
  const availW = width - 2 * PAD - NODE_W
  const availH = height - 2 * PAD - NODE_H
  const sx = rangeX > 0 ? availW / rangeX : Infinity
  const sy = rangeY > 0 ? availH / rangeY : Infinity
  const scale = Math.min(sx, sy)
  const k = Number.isFinite(scale) ? scale : 0
  const offX = (width - (rangeX * k + NODE_W)) / 2
  const offY = (height - (rangeY * k + NODE_H)) / 2
  const nodes: ThumbNode[] = src.map((n) => ({
    id: n.id, type: n.type, w: NODE_W, h: NODE_H,
    x: offX + (n.position.x - minX) * k,
    y: offY + (n.position.y - minY) * k,
  }))
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const edges: ThumbEdge[] = []
  for (const e of graph.edges ?? []) {
    const a = byId.get(e.source), b = byId.get(e.target)
    if (!a || !b) continue
    edges.push({ id: e.id, x1: a.x + a.w / 2, y1: a.y + a.h / 2, x2: b.x + b.w / 2, y2: b.y + b.h / 2 })
  }
  return { nodes, edges }
}

const FILL: Record<WorkflowNode['type'], string> = {
  start: 'fill-emerald-500/70 stroke-emerald-600 dark:stroke-emerald-400',
  end: 'fill-muted-foreground/50 stroke-muted-foreground',
  agent: 'fill-blue-500/70 stroke-blue-600 dark:stroke-blue-400',
  check: 'fill-amber-500/70 stroke-amber-600 dark:stroke-amber-400',
  join: 'fill-slate-400/70 stroke-slate-500 dark:stroke-slate-400',
  research: 'fill-teal-500/70 stroke-teal-600 dark:stroke-teal-400',
  review: 'fill-violet-500/70 stroke-violet-600 dark:stroke-violet-400',
}

export function TemplateThumbnail({ graph, className }: { graph: Pick<WorkflowGraph, 'nodes' | 'edges'>; className?: string }) {
  const { nodes, edges } = layoutThumbnail(graph)
  return (
    <svg
      viewBox={`0 0 ${THUMB_W} ${THUMB_H}`}
      role="img"
      aria-label={`Graph preview with ${nodes.length} ${nodes.length === 1 ? 'node' : 'nodes'}`}
      data-testid="template-thumbnail"
      className={cn('h-16 w-40 shrink-0 text-muted-foreground', className)}
    >
      {edges.map((e) => (
        <line key={e.id} data-testid="thumb-edge" x1={e.x1} y1={e.y1} x2={e.x2} y2={e.y2} stroke="currentColor" strokeOpacity={0.55} strokeWidth={1} />
      ))}
      {nodes.map((n) => (
        <rect key={n.id} data-testid="thumb-node" data-type={n.type} x={n.x} y={n.y} width={n.w} height={n.h} rx={2.5} strokeWidth={0.8} className={FILL[n.type] ?? FILL.join} />
      ))}
    </svg>
  )
}
