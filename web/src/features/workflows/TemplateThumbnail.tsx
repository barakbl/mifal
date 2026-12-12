// A tiny static picture of a workflow graph for template cards: rounded rects by node type, straight edges.
// Pure SVG (no xyflow); colours come from currentColor and theme-aware Tailwind classes.
import type { CheckKind, WorkflowGraph, WorkflowNode } from '@/lib/api/types'
import { cn } from '@/lib/utils'

export const THUMB_W = 160
export const THUMB_H = 64
const PAD = 6
const NODE_W = 18
const NODE_H = 9

export interface ThumbNode { id: string; type: WorkflowNode['type']; x: number; y: number; w: number; h: number; kind?: CheckKind }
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
    ...(n.type === 'check' && n.check_kind ? { kind: n.check_kind } : {}),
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
  start: 'fill-node-start/70 stroke-node-start',
  end: 'fill-node-end/50 stroke-node-end',
  agent: 'fill-node-agent/70 stroke-node-agent',
  check: 'fill-node-check/70 stroke-node-check',
  join: 'fill-node-join/70 stroke-node-join',
  research: 'fill-node-research/70 stroke-node-research',
  review: 'fill-node-review/70 stroke-node-review',
  studio: 'fill-node-review/70 stroke-node-review',
  net: 'fill-node-review/70 stroke-node-review',
  prod_verify: 'fill-node-prod/70 stroke-node-prod',
}

/** One or two letters that fit inside a thumbnail node. */
export const KIND_MARK: Record<CheckKind, string> = { test: 'T', lint: 'L', typecheck: 'TC', build: 'B', ci: 'CI', contract: 'CT', net: 'SN', net_first: 'NF' }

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
        <g key={n.id}>
          <rect data-testid="thumb-node" data-type={n.type} data-kind={n.kind} x={n.x} y={n.y} width={n.w} height={n.h} rx={2.5} strokeWidth={0.8} className={FILL[n.type] ?? FILL.join}>
            {n.kind && <title>{`${n.kind} check`}</title>}
          </rect>
          {n.kind && (
            <text data-testid="thumb-kind" x={n.x + n.w / 2} y={n.y + n.h / 2} textAnchor="middle" dominantBaseline="central" fontSize={5.5} fontWeight={600} className="fill-foreground" aria-hidden>
              {KIND_MARK[n.kind]}
            </text>
          )}
        </g>
      ))}
    </svg>
  )
}
