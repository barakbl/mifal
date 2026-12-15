import { memo } from 'react'
import { useInternalNode, type EdgeProps, type InternalNode } from '@xyflow/react'
import { useLod } from './useLod'

function box(n: InternalNode) {
  const p = n.internals.positionAbsolute
  const w = n.measured.width ?? n.width ?? 0
  const h = n.measured.height ?? n.height ?? 0
  return { cx: p.x + w / 2, cy: p.y + h / 2, hw: w / 2, hh: h / 2 }
}

/** Where the line from the centre of `a` to the centre of `b` leaves the rectangle of `a`. */
function edgePoint(a: ReturnType<typeof box>, b: ReturnType<typeof box>) {
  const dx = b.cx - a.cx
  const dy = b.cy - a.cy
  if (!dx && !dy) return { x: a.cx, y: a.cy }
  const t = 1 / Math.max(Math.abs(dx) / a.hw || 0, Math.abs(dy) / a.hh || 0, 1e-9)
  return { x: a.cx + dx * t, y: a.cy + dy * t }
}

/** An arrow from the linking note to the note it links to, from box edge to box edge. */
function LinkEdgeImpl({ id, source, target, data }: EdgeProps) {
  const s = useInternalNode(source)
  const t = useInternalNode(target)
  const lod = useLod()
  if (!s || !t) return null
  const many = (data as { many?: boolean } | undefined)?.many === true
  const dimmed = (data as { dimmed?: boolean } | undefined)?.dimmed === true
  if (lod === 3 && many) return null
  const a = box(s)
  const b = box(t)
  const p1 = edgePoint(a, b)
  const p2 = edgePoint(b, a)
  const far = lod >= 2
  return (
    <g data-testid="map-link" data-src={source} data-dst={target}>
      <path
        id={id}
        d={`M ${p1.x} ${p1.y} L ${p2.x} ${p2.y}`}
        fill="none"
        className="react-flow__edge-path"
        style={{ stroke: 'var(--muted-foreground)', strokeWidth: far ? 1 : 1.5, opacity: dimmed ? 0.08 : far ? 0.3 : 0.65 }}
        markerEnd={far ? undefined : 'url(#brain-map-arrow)'}
      />
    </g>
  )
}
export const LinkEdge = memo(LinkEdgeImpl)

/** The arrow head, defined once; `context-stroke` follows the colour of the line. */
export function ArrowDefs() {
  return (
    <svg style={{ position: 'absolute', width: 0, height: 0 }} aria-hidden>
      <defs>
        <marker id="brain-map-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" orient="auto-start-reverse">
          <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--muted-foreground)" />
        </marker>
      </defs>
    </svg>
  )
}
