import { memo } from 'react'
import { CheckIcon, ChevronRightIcon, CircleDashedIcon, HandIcon, XIcon } from 'lucide-react'
import { STEP_META } from '@/features/editor/lib/node-meta'
import type { RunRecord } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import type { ChipState, FlowColumn, FlowNode } from './lib/model'

const STATE_STYLE: Record<ChipState, string> = {
  pending: 'border-dashed text-muted-foreground bg-transparent',
  running: 'border-status-active/50 bg-status-active/10 text-foreground',
  waiting: 'border-brand/45 bg-brand/10 text-foreground',
  done: 'border-status-ok/35 bg-status-ok/8 text-foreground',
  failed: 'border-status-fail/45 bg-status-fail/10 text-foreground',
  warn: 'border-status-warn/45 bg-status-warn/10 text-foreground',
}
const STATE_LABEL: Record<ChipState, string> = { pending: 'pending', running: 'running', waiting: 'waiting for you', done: 'done', failed: 'failed', warn: 'changes requested' }

function StateMark({ state }: { state: ChipState }) {
  switch (state) {
    case 'done': return <CheckIcon className="size-3.5 text-status-ok-text" aria-hidden />
    case 'failed': return <XIcon className="size-3.5 text-status-fail-text" aria-hidden />
    case 'warn': return <XIcon className="size-3.5 text-status-warn-text" aria-hidden />
    case 'waiting': return <HandIcon className="size-3.5 text-brand" aria-hidden />
    case 'running':
      return (
        <span className="relative flex size-2.5 items-center justify-center" aria-hidden>
          <span className="absolute inset-0 rounded-full bg-status-active/60 motion-safe:animate-ping" />
          <span className="relative size-2 rounded-full bg-status-active" />
        </span>
      )
    default: return <CircleDashedIcon className="size-3.5 opacity-60" aria-hidden />
  }
}

function Chip({ node, onSelect }: { node: FlowNode; onSelect: (stepId: string) => void }) {
  const meta = STEP_META[node.type]
  const Icon = meta.icon
  return (
    <button
      type="button"
      data-testid="flow-chip"
      data-state={node.state}
      disabled={!node.stepId}
      onClick={() => node.stepId && onSelect(node.stepId)}
      aria-label={`${node.name}: ${STATE_LABEL[node.state]}`}
      className={cn('flex h-8 max-w-52 shrink-0 items-center gap-1.5 rounded-lg border px-2 text-left text-xs font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring/50 enabled:hover:bg-muted/60', STATE_STYLE[node.state])}
    >
      <span className={cn('flex size-4 shrink-0 items-center justify-center rounded', meta.tile)}><Icon className="size-2.5" aria-hidden /></span>
      <span className="truncate">{node.name}</span>
      <StateMark state={node.state} />
    </button>
  )
}

function Endpoint({ label, state }: { label: string; state: ChipState }) {
  return (
    <span data-testid="flow-endpoint" className={cn('flex h-8 shrink-0 items-center gap-1.5 rounded-full border px-2.5 text-xs font-medium', STATE_STYLE[state])}>
      {label}
      {state !== 'pending' && <StateMark state={state} />}
    </span>
  )
}

const GROUP_ORDER: ChipState[] = ['failed', 'waiting', 'running', 'warn', 'pending', 'done']

/** Phones: a parallel group as one chip (worst state wins) with a dot per branch; tapping jumps to the latest. */
function GroupChip({ column, onSelect }: { column: FlowColumn; onSelect: (stepId: string) => void }) {
  const states = column.nodes.map((n) => n.state)
  const state = GROUP_ORDER.find((s) => s !== 'done' && states.includes(s)) ?? (states.every((s) => s === 'done') ? 'done' : 'pending')
  const target = [...column.nodes].reverse().find((n) => n.stepId)?.stepId ?? null
  const DOT: Record<ChipState, string> = {
    pending: 'bg-muted-foreground/30', running: 'bg-status-active', waiting: 'bg-brand', done: 'bg-status-ok', failed: 'bg-status-fail', warn: 'bg-status-warn',
  }
  return (
    <button
      type="button"
      data-testid="flow-group-chip"
      data-state={state}
      disabled={!target}
      onClick={() => target && onSelect(target)}
      aria-label={`${column.title}: ${column.nodes.map((n) => `${n.name} ${STATE_LABEL[n.state]}`).join(', ')}`}
      className={cn('flex h-8 shrink-0 items-center gap-1.5 rounded-lg border px-2 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/50 sm:hidden', STATE_STYLE[state])}
    >
      <span className="truncate">{column.title}</span>
      <span className="flex items-center gap-0.5" aria-hidden>
        {column.nodes.map((n) => <span key={n.nodeId} className={cn('size-1.5 rounded-full', DOT[n.state])} />)}
      </span>
    </button>
  )
}

const Arrow = () => <ChevronRightIcon className="size-3.5 shrink-0 text-muted-foreground/60" aria-hidden />

export const FlowStrip = memo(function FlowStrip({ columns, status, onSelect }: { columns: FlowColumn[]; status: RunRecord['status']; onSelect: (stepId: string) => void }) {
  if (columns.length === 0) return null
  const started = columns.some((c) => c.nodes.some((n) => n.state !== 'pending')) || status === 'running' || status === 'waiting' || status === 'succeeded'
  const endState: ChipState = status === 'succeeded' ? 'done' : 'pending'
  return (
    <nav aria-label="Flow" data-testid="flow-strip" className="-mx-4 overflow-x-auto px-4 pb-1 sm:mx-0 sm:px-0">
      <div className="flex w-max min-w-full items-center gap-1.5 py-0.5">
        <Endpoint label="Start" state={started ? 'done' : 'pending'} />
        {columns.map((c) => (
          <div key={c.id} className="flex items-center gap-1.5">
            <Arrow />
            {c.group ? (
              <>
                <div className="flex flex-col gap-1 rounded-xl border bg-muted/30 p-1 max-sm:hidden" role="group" aria-label={c.title}>
                  {c.nodes.map((n) => <Chip key={n.nodeId} node={n} onSelect={onSelect} />)}
                </div>
                <GroupChip column={c} onSelect={onSelect} />
              </>
            ) : (
              c.nodes.map((n) => <Chip key={n.nodeId} node={n} onSelect={onSelect} />)
            )}
          </div>
        ))}
        <Arrow />
        <Endpoint label="Done" state={endState} />
      </div>
    </nav>
  )
})
