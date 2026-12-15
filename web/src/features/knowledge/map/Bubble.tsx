import { createContext, memo, useContext } from 'react'
import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import { CheckIcon, FolderIcon, HashIcon, HouseIcon, LayersIcon, PlayIcon, RulerIcon, ScaleIcon, TriangleAlertIcon, type LucideIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { CLUSTER_LABEL, clusterColor, repoColor, type Cluster } from './style'
import type { Circle } from './overview'

export type BubbleData = { circle: Circle; whole: boolean }
/** What a circle does when it is opened (click, Enter or Space). */
export const OpenCircle = createContext<(c: Circle) => void>(() => undefined)

export const CLUSTER_ICON: Record<Cluster, LucideIcon> = {
  hub: HouseIcon, 'how-to-run': PlayIcon, gotcha: TriangleAlertIcon, convention: RulerIcon, decision: ScaleIcon, topic: HashIcon, note: LayersIcon,
}

/** The health line of a circle: what needs a look, or that nothing does. */
export function healthLines(c: Pick<Circle, 'stale' | 'broken' | 'pending' | 'never'>): { key: string; text: string }[] {
  const out = [
    c.stale ? { key: 'stale', text: `${c.stale} stale` } : null,
    c.broken ? { key: 'broken', text: `${c.broken} broken` } : null,
    c.pending ? { key: 'pending', text: `${c.pending} pending` } : null,
    c.never ? { key: 'never', text: `${c.never} unopened` } : null,
  ].filter((x): x is { key: string; text: string } => x !== null)
  return out
}

const MARK: Record<string, string> = {
  stale: 'size-2 rounded-full bg-[var(--map-warn)]',
  broken: 'size-2 rotate-45 bg-[var(--map-bad)]',
  pending: 'size-2 border border-dashed border-current',
  never: 'size-2 rounded-full border border-current',
}

function BubbleImpl({ data }: NodeProps<Node<BubbleData>>) {
  const { circle: c, whole } = data
  const open = useContext(OpenCircle)
  const Icon = c.kind === 'repo' ? (c.middle ? HashIcon : FolderIcon) : CLUSTER_ICON[c.cluster]
  const label = c.kind === 'cluster' ? CLUSTER_LABEL[c.cluster] : c.label
  const lines = c.middle || c.kind === 'hub' ? [] : healthLines(c)
  const color = c.kind === 'repo' ? (c.middle ? 'var(--foreground)' : repoColor(c.color)) : c.kind === 'hub' ? 'var(--foreground)' : clusterColor(c.cluster)
  const healthy = lines.length === 0 && !c.middle && c.kind !== 'hub'
  const line = (l: { key: string; text: string }) => (
    <span key={l.key} data-health={l.key} className="inline-flex items-center gap-1 whitespace-nowrap text-[13px] leading-tight text-muted-foreground"><span aria-hidden className={cn('shrink-0', MARK[l.key])} />{l.text}</span>
  )
  const summary = `${label}, ${c.count} ${c.count === 1 ? 'note' : 'notes'}${lines.map((l) => `, ${l.text}`).join('')}`
  return (
    <div
      data-testid="map-bubble"
      data-cluster={c.kind === 'repo' ? undefined : c.cluster}
      data-repo={c.repo}
      data-kind={c.kind}
      data-count={c.count}
      role="button"
      tabIndex={0}
      aria-label={c.middle || c.kind === 'hub' ? `${label}, ${c.count} notes` : `${summary}. ${whole && c.kind === 'repo' ? 'Open its clusters' : 'Zoom into its notes'}`}
      onClick={() => open(c)}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); open(c) } }}
      style={{ width: c.r * 2, height: c.r * 2, ['--tc' as string]: color, background: 'color-mix(in oklch, var(--tc) 12%, var(--background))' }}
      className={cn(
        'relative flex cursor-pointer flex-col items-center justify-center rounded-full border-[1.5px] border-[var(--tc)] text-center text-foreground shadow-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring',
        (c.middle || c.kind === 'hub') && 'border-2 border-foreground !bg-background',
      )}
    >
      <Handle type="target" position={Position.Top} isConnectable={false} className="!pointer-events-none !opacity-0" />
      <Handle type="source" position={Position.Bottom} isConnectable={false} className="!pointer-events-none !opacity-0" />
      <Icon aria-hidden className="size-4 text-[var(--tc)]" />
      <span className={cn('max-w-[88%] text-[15px] font-bold leading-tight', c.middle ? 'text-balance' : 'truncate')}>{label}</span>
      {c.middle || c.kind === 'hub'
        ? (
          <span className="flex flex-col text-[13px] leading-tight text-muted-foreground">
            {c.sub && <span className="max-w-full truncate px-2">{c.sub}</span>}
            <span className="tabular-nums">{c.count} notes</span>
          </span>
        )
        : <span className="text-[28px] font-bold leading-none tabular-nums">{c.count}</span>}
      {c.clusters !== undefined && <span className="text-[13px] leading-tight text-muted-foreground">{c.clusters} clusters</span>}
      {healthy && <span data-health="ok" className="inline-flex items-center gap-1 text-[13px] leading-tight text-[var(--map-ok)]"><CheckIcon aria-hidden className="size-3" />healthy</span>}
      {lines.length > 0 && <span className="flex flex-col items-center gap-0.5">{lines.slice(0, 1).map(line)}</span>}
      {lines.length > 1 && <span className="absolute left-1/2 top-full mt-1 flex -translate-x-1/2 flex-col items-center gap-0.5">{lines.slice(1).map(line)}</span>}
    </div>
  )
}
export const BubbleNode = memo(BubbleImpl)
