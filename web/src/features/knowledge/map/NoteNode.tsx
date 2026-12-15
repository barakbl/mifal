import { createContext, memo, useContext } from 'react'
import { MapDecor } from './decor'
import { Handle, Position, useReactFlow, useViewportStore, type Node, type NodeProps } from '@xyflow/react'
import { cn } from '@/lib/utils'
import type { BrainMapNote } from '@/lib/api/types'
import { BOX, CLUSTER_LABEL, clusterColor, clusterOf, repoColor, usageOf, type BoxSize } from './style'
import { useSaveMapPositions } from '../hooks'
import { HEALTH_BY_KEY, healthOf } from './health'
import { useLod } from './useLod'

export type NoteNodeData = { note: BrainMapNote; size: BoxSize }
/** A label over a block: a type (repo scope), or in the whole-brain scope a repo (`label`) or one of its types (`level` type). */
export type ClusterNodeData = { cluster: ReturnType<typeof clusterOf>; count: number; label?: string; color?: number; level?: 'repo' | 'type'; /** a frame around the block's boxes (one repo) */ frame?: boolean; stale?: number; broken?: number }

/** The id of the note whose panel is open, so its box can show it. */
export const SelectedNote = createContext<string | null>(null)
/** What a box does when it is opened from the keyboard (Enter or Space). */
export const OpenNote = createContext<(id: string) => void>(() => undefined)

const NUDGE: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }

function NoteNodeImpl({ data }: NodeProps<Node<NoteNodeData>>) {
  const { note, size } = data
  const rf = useReactFlow()
  const save = useSaveMapPositions()
  // keyboard route: Tab to a box, arrow keys move it (Shift = bigger step) and the position is saved like a drag
  const selected = useContext(SelectedNote) === note.id
  const open = useContext(OpenNote)
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      e.stopPropagation()
      open(note.id)
      return
    }
    const d = NUDGE[e.key]
    if (!d) return
    e.preventDefault()
    e.stopPropagation()
    const cur = rf.getNode(note.id)
    if (!cur || cur.draggable === false) return // the whole-brain map is not movable
    const step = e.shiftKey ? 50 : 10
    const pos = { x: Math.round(cur.position.x + d[0] * step), y: Math.round(cur.position.y + d[1] * step) }
    rf.updateNode(note.id, { position: pos })
    save.mutate({ [note.id]: pos })
  }
  const lod = useLod()
  const cluster = clusterOf(note)
  const used = usageOf(note)
  const { w, h } = BOX[size]
  const decor = useContext(MapDecor).get(note.id)
  const health = healthOf(note)
  const has = (k: (typeof health)[number]) => health.includes(k)
  return (
    <div
      data-testid="map-note"
      data-id={note.id}
      data-type={cluster}
      data-size={size}
      data-lod={lod}
      data-health={health.join(' ')}
      data-dimmed={decor?.dim ? 'true' : undefined}
      data-hit={decor?.hit ? '' : undefined}
      data-dim={decor?.dim ? '' : undefined}
      data-active={decor?.active ? '' : undefined}
      data-focus={decor?.focus}
      data-selected={selected || undefined}
      role="group"
      tabIndex={0}
      onKeyDown={onKeyDown}
      aria-label={`${note.title}, ${CLUSTER_LABEL[cluster]}, used ${used} ${used === 1 ? 'time' : 'times'}${health.map((k) => `, ${HEALTH_BY_KEY[k]?.long ?? k}`).join('')}`}
      style={{ width: w, height: h, ['--tc' as string]: clusterColor(cluster) }}
      className={cn(
        'relative cursor-pointer overflow-hidden transition-opacity focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring rounded-lg border bg-card text-card-foreground shadow-sm min-h-11',
        lod >= 2 ? 'border-transparent bg-[var(--tc)]' : 'border-l-[5px] border-l-[var(--tc)]',
        selected && 'outline-2 outline-offset-2 outline-primary',
        note.is_hub && lod < 2 && 'ring-2 ring-[var(--tc)]/40',
        has('never') && 'opacity-55',
        has('pending') && '!border-dashed !border-[var(--tc)]',
        has('broken') && 'outline outline-2 -outline-offset-2 outline-[var(--map-bad)]',
        decor?.dim && '!opacity-15 saturate-50',
        decor?.hit && 'ring-[3px] ring-[var(--tc)] ring-offset-2 ring-offset-background shadow-lg',
        decor?.active && 'ring-4',
        decor?.focus === 'self' && 'ring-4 ring-[var(--tc)] ring-offset-2 ring-offset-background shadow-lg',
      )}
    >
      {/* the edges need a handle on each box to find it; they are drawn box edge to box edge, so these are not shown */}
      <Handle type="target" position={Position.Top} isConnectable={false} className="!pointer-events-none !opacity-0" />
      <Handle type="source" position={Position.Bottom} isConnectable={false} className="!pointer-events-none !opacity-0" />
      {(has('broken') || has('stale')) && (
        <span aria-hidden data-testid="map-dot" data-dot={has('broken') ? 'broken' : 'stale'} className={cn('absolute right-1.5 top-1.5 size-2.5 rounded-full', has('broken') ? 'bg-[var(--map-bad)]' : 'bg-[var(--map-warn)]', lod >= 2 && 'ring-2 ring-background')} />
      )}
      {has('new') && lod < 3 && (
        <span data-testid="map-new-badge" className="absolute bottom-1 right-1.5 rounded-full bg-primary px-1.5 py-px text-[9px] font-bold uppercase leading-none text-primary-foreground">New</span>
      )}
      {lod < 2 && (
        <div className="flex h-full flex-col justify-center gap-0.5 px-3">
          {lod === 0 && <div data-testid="map-note-kind" className="truncate pr-4 text-[10.5px] font-semibold uppercase leading-none tracking-wide text-[var(--tc)]">{note.kind || CLUSTER_LABEL[cluster]}</div>}
          <div className={cn('font-medium leading-snug', lod === 0 ? 'line-clamp-1 text-[13px] font-semibold' : 'line-clamp-1 text-[15px]')}>{note.title}</div>
          {lod === 0 && note.summary && <div data-testid="map-note-summary" className="truncate text-[12px] leading-snug text-muted-foreground">{note.summary}</div>}
          {lod === 0 && <div data-testid="map-note-usage" className="truncate text-[11px] tabular-nums leading-none text-muted-foreground">{note.opened} opened · {note.cited} cited</div>}
        </div>
      )}
    </div>
  )
}
export const NoteNode = memo(NoteNodeImpl)

function ClusterNodeImpl({ data }: NodeProps<Node<ClusterNodeData>>) {
  // far out the label grows with the zoom out, so it stays about the size of a button on screen
  const zoom = useViewportStore((s) => (s.transform[2] >= 0.6 ? 1 : Math.round(s.transform[2] * 50) / 50))
  const px = zoom >= 1 ? 13 : Math.min(300, 15 / Math.max(zoom, 0.02))
  return (
    <div
      data-testid="map-cluster"
      data-cluster={data.cluster}
      data-level={data.level}
      style={{ ['--tc' as string]: data.label ? repoColor(data.color ?? 0) : clusterColor(data.cluster), fontSize: data.level === 'repo' ? px * 1.5 : px }}
      className={cn('pointer-events-none flex h-full overflow-visible', data.frame ? 'items-start rounded-2xl border border-dashed border-[var(--tc)]/50 bg-[var(--tc)]/[0.04]' : 'items-end')}
    >
      <span className={cn('inline-flex items-center gap-[0.5em] whitespace-nowrap rounded-full border bg-background/90 px-[0.8em] py-[0.25em] font-semibold shadow-sm', data.frame && '-mt-[0.1em] -ml-px border-[var(--tc)]/60')}>
        <span className="size-[0.8em] rounded-full bg-[var(--tc)]" />
        {data.label ?? CLUSTER_LABEL[data.cluster]}
        <span className="font-normal tabular-nums text-muted-foreground">{data.count}</span>
        {data.frame && !!data.stale && <span data-testid="map-cluster-stale" className="inline-flex items-center gap-[0.25em] text-[0.85em] font-normal"><span aria-hidden className="size-[0.6em] rounded-full bg-[var(--map-warn)]" />{data.stale}</span>}
        {data.frame && !!data.broken && <span data-testid="map-cluster-broken" className="inline-flex items-center gap-[0.25em] text-[0.85em] font-normal"><span aria-hidden className="size-[0.55em] rotate-45 bg-[var(--map-bad)]" />{data.broken}</span>}
      </span>
    </div>
  )
}
export const ClusterNode = memo(ClusterNodeImpl)
