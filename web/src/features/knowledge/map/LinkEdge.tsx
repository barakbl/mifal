import { memo, useContext } from 'react'
import { useInternalNode, type EdgeProps, type InternalNode } from '@xyflow/react'
import { MapDecor } from './decor'
import { useLod } from './useLod'

type Data = { count?: number; many?: boolean; kind?: 'link' | 'source' | 'paths' | 'together'; weight?: number; stroke?: number }

/** Own line style per kind: links solid grey with an arrow, same run dashed, same code paths dotted, used together a solid
 *  coloured line that is thicker the more steps opened both. */
const STYLE = {
  source: { stroke: 'var(--map-edge-source)', dash: '7 5', width: 1.75, cap: 'butt' as const },
  paths: { stroke: 'var(--map-edge-paths)', dash: '0.1 5', width: 2.6, cap: 'round' as const },
  together: { stroke: 'var(--map-edge-together)', dash: undefined, width: 3, cap: 'round' as const },
}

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
  const decor = useContext(MapDecor)
  if (!s || !t) return null
  const d = (data ?? {}) as Data
  const many = d.many === true
  const kind = d.kind ?? 'link'
  const derived = kind === 'link' ? undefined : STYLE[kind]
  const faded = decor.get(source)?.dim === true || decor.get(target)?.dim === true
  if (lod === 3 && many) return null
  const a = box(s)
  const b = box(t)
  if (d.count !== undefined) {
    // between two circles of the overview: from rim to rim, the number of links on the line
    const dx = b.cx - a.cx
    const dy = b.cy - a.cy
    const len = Math.hypot(dx, dy) || 1
    const x1 = a.cx + (dx / len) * a.hw
    const y1 = a.cy + (dy / len) * a.hw
    const x2 = b.cx - (dx / len) * b.hw
    const y2 = b.cy - (dy / len) * b.hw
    const dim = faded ? 0.1 : 1
    return (
      <g data-testid="map-link" data-kind="count" data-src={source} data-dst={target} data-count={d.count} opacity={dim}>
        <path id={id} d={`M ${x1} ${y1} L ${x2} ${y2}`} fill="none" className="react-flow__edge-path" style={{ stroke: 'var(--muted-foreground)', strokeWidth: Math.min(7, 1.5 + Math.sqrt(d.count) * 0.9), opacity: 0.45 }} />
        <text x={(x1 + x2) / 2} y={(y1 + y2) / 2} textAnchor="middle" dominantBaseline="central" data-testid="map-link-count" className="fill-foreground text-[13px] font-medium tabular-nums" style={{ paintOrder: 'stroke', stroke: 'var(--background)', strokeWidth: 5, strokeLinejoin: 'round' }}>{d.count}</text>
      </g>
    )
  }
  const p1 = edgePoint(a, b)
  const p2 = edgePoint(b, a)
  const far = lod >= 2
  return (
    <g data-testid="map-link" data-kind={kind} data-src={source} data-dst={target} data-weight={d.weight}>
      <path
        id={id}
        d={`M ${p1.x} ${p1.y} L ${p2.x} ${p2.y}`}
        fill="none"
        className="react-flow__edge-path"
        style={derived ? {
          stroke: derived.stroke, strokeWidth: far ? Math.max(1, (d.stroke ?? derived.width) * 0.6) : (d.stroke ?? derived.width),
          strokeDasharray: far ? undefined : derived.dash, strokeLinecap: derived.cap, opacity: (faded ? 0.12 : far ? 0.4 : 0.8) * (kind === 'together' ? 0.75 : 1),
        } : { stroke: 'var(--muted-foreground)', strokeWidth: far ? 1 : 1.5, opacity: faded ? 0.1 : far ? 0.3 : 0.65 }}
        markerEnd={far || derived ? undefined : 'url(#brain-map-arrow)'}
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
