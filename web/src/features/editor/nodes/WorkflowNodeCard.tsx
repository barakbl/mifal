import { Hint } from '@/components/hint'
import { memo, useCallback, useRef } from 'react'
import { Handle, Position, useViewportStore, type NodeProps } from '@xyflow/react'
import { AlertCircle, AlertTriangle } from 'lucide-react'
import { cn } from '@/lib/utils'
import { RESEARCH_DEFAULT_MODEL, type Outcome } from '@/lib/api/types'
import { useEditor, useEditorShallow, useView } from '../lib/context'
import { useAgents, useChecks } from '../lib/queries'
import { AUTONOMOUS_TOGGLE, placeOf } from '../lib/autonomous'
import { useFeature } from '@/features/toggles/useFeature'
import { checkKindSubtitle, CI_META, NODE_META, OUTCOME_COLOR } from '../lib/node-meta'
import { OUTCOME_LABEL, outcomesFor, resolveRole } from '../model/connection'
import { useEditorUi } from '../lib/ui-store'
import type { FlowNode } from '../model/mapping'
import type { DiffMark } from '../lib/diff'

/**
 * Below 0.5 zoom the card collapses to icon + name, drawn at a constant on-screen size so an overview of a long
 * flow stays readable. Returns 1 when not collapsed, else the zoom quantised to 0.05 (limits re-renders).
 */
function useCollapsedZoom(): number {
  return useViewportStore((s) => (s.transform[2] >= 0.5 ? 1 : Math.max(0.1, Math.round(s.transform[2] * 20) / 20)))
}

function useSubtitle(node: FlowNode['data']['node']): { text: string; muted?: boolean; warn?: boolean } {
  const agents = useAgents().data
  const checks = useChecks().data
  const inputs = useEditor((s) => (node.type === 'join' ? new Set(s.graph.edges.filter((e) => e.target === node.id).map((e) => e.source)).size : 0))
  switch (node.type) {
    case 'start':
      return { text: node.trigger_label || 'no trigger label', muted: !node.trigger_label }
    case 'agent': {
      if (!node.agent) return { text: 'No agent selected', muted: true }
      const a = agents?.find((x) => x.file === node.agent)
      const model = node.model || a?.model
      const effort = node.effort
      return { text: `${node.agent}${model ? ` · ${model}` : ''}${effort ? ` · ${effort}` : ''}` }
    }
    case 'check': {
      if (node.check_kind) return { text: checkKindSubtitle(node.check_kind) }
      if (node.check_id == null) return { text: 'No check selected', muted: true }
      const c = checks?.find((x) => x.id === node.check_id)
      if (!c) return { text: checks ? `#${node.check_id} (unknown)` : `#${node.check_id}`, warn: !!checks }
      return { text: `${c.path} · #${c.id}`, warn: c.missing }
    }
    case 'join':
      return inputs ? { text: `waits for ${inputs} branch${inputs === 1 ? '' : 'es'}` } : { text: 'no incoming branches', muted: true }
    case 'end':
      return { text: node.final_label || 'no final label', muted: !node.final_label }
    case 'research': {
      const full = node.model || RESEARCH_DEFAULT_MODEL
      const model = full.match(/opus|sonnet|haiku/)?.[0] ?? full
      return { text: `≤${node.max_agents} agents · ${model}${node.effort ? ` · ${node.effort}` : ''}` }
    }
    case 'review':
      return { text: 'Waits for you' }
    case 'net':
      return { text: 'Waits here while the safety net is built' }
    case 'studio':
      return { text: 'Parks the run in the studio' }
    case 'prod_verify': {
      const suites = node.suites.length ? node.suites.join(' + ') : 'all suites'
      return { text: `${suites}${node.wait_s ? ` · wait ${node.wait_s}s` : ''}` }
    }
  }
}

const DIFF_CARD: Record<DiffMark, string> = {
  added: 'border-status-ok ring-2 ring-status-ok/40',
  removed: 'border-dashed border-destructive opacity-70 ring-2 ring-destructive/30',
  changed: 'border-status-warn ring-2 ring-status-warn/45',
  moved: 'border-status-warn/60 ring-1 ring-status-warn/30',
}
const DIFF_BADGE: Record<DiffMark, { label: string; cls: string }> = {
  added: { label: 'Added', cls: 'bg-status-ok text-white' },
  removed: { label: 'Removed', cls: 'bg-destructive text-white' },
  changed: { label: 'Changed', cls: 'bg-status-warn text-black' },
  moved: { label: 'Moved', cls: 'bg-status-warn/70 text-black' },
}
function DiffBadge({ mark }: { mark: DiffMark }) {
  const b = DIFF_BADGE[mark]
  return (
    <span
      data-testid="diff-badge"
      className={cn('absolute -top-2.5 right-3 z-10 rounded-full px-2 py-px text-[10px] leading-4 font-semibold shadow-sm', b.cls)}
    >
      {b.label}
    </span>
  )
}

const LONG_PRESS_MS = 480

/** React Flow-style connection dot: small, neutral, grows on hover; generous invisible hit area. */
const HANDLE_CLS = cn(
  '!size-2.5 !min-h-0 !min-w-0 !border-0 !bg-muted-foreground/55 transition-[transform,background-color] duration-150',
  'hover:!scale-150 hover:!bg-foreground/80 data-[used]:!bg-muted-foreground/80',
  "after:absolute after:-inset-3 after:content-['']",
  '[@media(pointer:coarse)]:!size-3.5',
)

function WorkflowNodeCardImpl({ id, data, selected }: NodeProps<FlowNode>) {
  const { node, severity, issues, usedOutcomes, diff } = data
  const meta = NODE_META[node.type]
  const Icon = node.type === 'check' && node.check_kind === 'ci' ? CI_META.icon : meta.icon
  const z = useCollapsedZoom()
  const collapsed = z < 1
  // on-screen px -> flow px while collapsed; below 0.42 the icon tile is dropped to leave room for the name
  const px = (n: number) => `${n / z}px`
  const showTile = !collapsed || z >= 0.42
  const sub = useSubtitle(node)
  const outcomes = useEditorShallow((s) => outcomesFor(node, s.graph, s.agents))
  // #1526: a reviewer or check that waits for the gate of an autonomous umbrella (only while the toggle is on)
  const autonomousOn = useFeature(AUTONOMOUS_TOGGLE) === true
  const isReviewer = useEditor((s) => node.type === 'agent' && resolveRole(s.graph, node, s.agents) === 'reviewer')
  const atTheGate = autonomousOn && placeOf(node, isReviewer) === 'gate'

  // long-press (touch) opens the node action sheet
  const { readOnly } = useView()
  const press = useRef<{ t: number; x: number; y: number } | null>(null)
  const cancel = useCallback(() => {
    if (press.current) window.clearTimeout(press.current.t)
    press.current = null
  }, [])
  const onPointerDown = (e: React.PointerEvent) => {
    if (e.pointerType !== 'touch' || readOnly) return
    cancel()
    const { clientX: x, clientY: y } = e
    press.current = {
      x, y,
      t: window.setTimeout(() => {
        press.current = null
        navigator.vibrate?.(10)
        useEditorUi.getState().set({ nodeSheetId: id })
      }, LONG_PRESS_MS),
    }
  }
  const onPointerMove = (e: React.PointerEvent) => {
    const p = press.current
    if (p && Math.hypot(e.clientX - p.x, e.clientY - p.y) > 8) cancel()
  }

  return (
    <div
      data-testid={`node-${id}`}
      data-node-type={node.type}
      data-selected={selected || undefined}
      data-diff={diff}
      aria-label={`${meta.label} node ${node.name}`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={cancel}
      onPointerCancel={cancel}
      onContextMenu={(e) => {
        if ((e.nativeEvent as PointerEvent).pointerType === 'touch') e.preventDefault()
      }}
      className={cn(
        'group relative w-[272px] select-none rounded-2xl border bg-card/85 text-card-foreground backdrop-blur-sm',
        'shadow-[0_7px_9px_0_rgb(0_0_0/0.03)] transition-[box-shadow,border-color] duration-200',
        'hover:shadow-[0_12px_28px_-8px_rgb(0_0_0/0.14)] dark:shadow-[0_7px_14px_0_rgb(0_0_0/0.25)]',
        selected ? cn('ring-4 shadow-[0_12px_28px_-8px_rgb(0_0_0/0.16)]', meta.selected) : 'border-border/80 hover:border-foreground/20',
        severity === 'error' && !selected && 'border-destructive/50',
        diff && DIFF_CARD[diff],
      )}
    >
      {diff && <DiffBadge mark={diff} />}

      {node.type === 'prod_verify' && !collapsed && (
        <span
          data-testid="after-merge-label"
          className="absolute -top-6 left-1 text-[11px] font-semibold tracking-wide text-node-prod uppercase"
        >
          After merge
        </span>
      )}

      {node.type !== 'start' && node.type !== 'prod_verify' && (
        <Handle
          id="in"
          type="target"
          position={Position.Left}
          style={{ top: 30 }}
          className={HANDLE_CLS}
        />
      )}

      <div
        className={cn('flex items-center gap-3', !collapsed && 'border-b border-border/70 px-4 py-3')}
        style={collapsed ? { gap: px(6), minHeight: px(28), padding: `${px(5)} ${px(5)} ${px(5)} ${px(8)}` } : undefined}
      >
        {showTile && (
          <span
            className={cn('grid shrink-0 place-items-center rounded-xl', meta.tile, !collapsed && 'size-9')}
            style={collapsed ? { width: px(20), height: px(20), borderRadius: px(5) } : undefined}
          >
            <Icon className={collapsed ? undefined : 'size-[18px]'} style={collapsed ? { width: px(13), height: px(13) } : undefined} aria-hidden />
          </span>
        )}
        {collapsed ? (
          <>
            <span
              className="min-w-0 flex-1 line-clamp-2 leading-tight font-semibold [overflow-wrap:anywhere]"
              style={{ fontSize: px(12) }}
            >
              {node.name || <span className="text-muted-foreground">Unnamed</span>}
            </span>
            {atTheGate && (
              <span
                data-testid="at-the-gate"
                className="shrink-0 rounded-full border border-border bg-muted leading-none font-medium text-muted-foreground"
                style={{ fontSize: px(9), padding: `${px(2)} ${px(5)}` }}
              >
                At the gate
              </span>
            )}
          </>
        ) : (
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="truncate text-[14px] font-semibold leading-5 tracking-[-0.01em]">
              {node.name || <span className="text-muted-foreground">Unnamed</span>}
            </span>
            <span className="flex min-w-0 items-center gap-1.5">
              <span className={cn('text-[11px] font-medium leading-4', meta.text)}>{meta.label}</span>
              {atTheGate && (
                <span
                  data-testid="at-the-gate"
                  className="shrink-0 rounded-full border border-border bg-muted px-1.5 text-[10px] leading-4 font-medium text-muted-foreground"
                >
                  At the gate
                </span>
              )}
            </span>
          </span>
        )}
        {severity && (
          <Hint focusable={false} text={issues.join(' ')}><span
            role="img"
            aria-label={`${severity === 'error' ? 'Error' : 'Warning'}: ${issues.join(' ')}`}
            data-severity={severity}
            className={cn('shrink-0', severity === 'error' ? 'text-destructive' : 'text-node-check')}
          >
            {severity === 'error'
              ? <AlertCircle className="size-4" style={collapsed ? { width: px(12), height: px(12) } : undefined} />
              : <AlertTriangle className="size-4" style={collapsed ? { width: px(12), height: px(12) } : undefined} />}
          </span></Hint>
        )}
      </div>

      {!collapsed && (
        <div className="px-4 py-3">
          <p
            className={cn(
              'truncate rounded-lg bg-muted/60 px-2.5 py-1.5 font-mono text-[11.5px] leading-4',
              sub.warn ? 'text-node-check' : sub.muted ? 'text-muted-foreground/70 italic' : 'text-muted-foreground',
            )}
          ><Hint text={sub.text}>
            {sub.text}
          </Hint></p>
        </div>
      )}

      {outcomes.map((o) => (
        <OutcomeRow key={o} outcome={o} used={usedOutcomes.includes(o)} collapsed={collapsed} />
      ))}
    </div>
  )
}

function OutcomeRow({ outcome, used, collapsed }: { outcome: Outcome; used: boolean; collapsed: boolean }) {
  const color = OUTCOME_COLOR[outcome]
  return (
    <div className={cn('relative flex items-center justify-end gap-1.5 pr-4', collapsed ? 'h-4' : 'h-8 border-t border-border/70 last:rounded-b-2xl')}>
      {!collapsed && (
        <span className="font-mono text-[11px] font-medium leading-none text-muted-foreground" style={outcome === 'done' ? undefined : { color }}>
          {OUTCOME_LABEL[outcome]}
        </span>
      )}
      <Handle
        id={outcome}
        type="source"
        position={Position.Right}
        data-outcome={outcome}
        aria-label={`${outcome} output`}
        data-used={used || undefined}
        style={{ right: -5 }}
        className={HANDLE_CLS}
      />
    </div>
  )
}

export const WorkflowNodeCard = memo(WorkflowNodeCardImpl)
