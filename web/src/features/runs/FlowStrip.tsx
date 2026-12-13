import { memo, useState } from 'react'
import { CheckIcon, ChevronDownIcon, ChevronRightIcon, CircleDashedIcon, GitMergeIcon, HandIcon, MinusIcon, RocketIcon, XIcon } from 'lucide-react'
import { STEP_META } from '@/features/editor/lib/node-meta'
import type { RunRecord } from '@/lib/api/types'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { groupSummary, type ChipState, type FlowColumn, type FlowNode, type StageNode } from './lib/model'

const STATE_STYLE: Record<ChipState, string> = {
  pending: 'border-dashed text-muted-foreground bg-transparent',
  running: 'border-status-active/50 bg-status-active/10 text-foreground',
  waiting: 'border-brand/45 bg-brand/10 text-foreground',
  done: 'border-status-ok/35 bg-status-ok/8 text-foreground',
  failed: 'border-status-fail/45 bg-status-fail/10 text-foreground',
  warn: 'border-status-warn/45 bg-status-warn/10 text-foreground',
  skipped: 'border-dashed text-muted-foreground/70 bg-transparent',
}
const STATE_LABEL: Record<ChipState, string> = { pending: 'pending', running: 'running', waiting: 'waiting for you', done: 'done', failed: 'failed', warn: 'changes requested', skipped: 'not needed' }

function StateMark({ state }: { state: ChipState }) {
  switch (state) {
    case 'done': return <CheckIcon className="size-3.5 text-status-ok-text" aria-hidden />
    case 'failed': return <XIcon className="size-3.5 text-status-fail-text" aria-hidden />
    case 'warn': return <XIcon className="size-3.5 text-status-warn-text" aria-hidden />
    case 'skipped': return <MinusIcon className="size-3.5 opacity-60" aria-hidden />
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

/** A parallel group as one node: "5 reviewers · 2 asked for changes" (worst state wins). It opens to the list of its steps. */
function GroupNode({ column, onSelect }: { column: FlowColumn; onSelect: (stepId: string) => void }) {
  const [open, setOpen] = useState(false)
  const { label, state } = groupSummary(column)
  const DOT: Record<ChipState, string> = {
    pending: 'bg-muted-foreground/30', running: 'bg-status-active', waiting: 'bg-brand', done: 'bg-status-ok', failed: 'bg-status-fail', warn: 'bg-status-warn', skipped: 'bg-muted-foreground/20',
  }
  return (
    <div className={cn('flex flex-col gap-1', open && 'rounded-xl border bg-muted/30 p-1')} role="group" aria-label={column.title}>
      <button
        type="button"
        data-testid="flow-group-node"
        data-state={state}
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        aria-label={`${column.title}: ${label}`}
        className={cn('flex h-8 shrink-0 items-center gap-1.5 rounded-lg border px-2 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/50 max-md:h-9', STATE_STYLE[state])}
      >
        <span className="truncate">{label}</span>
        <span className="flex items-center gap-0.5" aria-hidden>
          {column.nodes.map((n) => <span key={n.nodeId} className={cn('size-1.5 rounded-full', DOT[n.state])} />)}
        </span>
        <ChevronDownIcon className={cn('size-3.5 transition-transform', open && 'rotate-180')} aria-hidden />
      </button>
      {open && column.nodes.map((n) => <Chip key={n.nodeId} node={n} onSelect={onSelect} />)}
    </div>
  )
}

/** The Merge and Prod verify stages after Done. */
function StageChip({ stage, onSelect }: { stage: StageNode; onSelect: (id: StageNode['id']) => void }) {
  const Icon = stage.id === 'merge' ? GitMergeIcon : RocketIcon
  const canOpen = stage.canOpen !== false
  return (
    <button
      type="button"
      data-testid="flow-stage"
      data-stage={stage.id}
      data-state={stage.state}
      aria-disabled={canOpen ? undefined : true}
      title={canOpen ? undefined : `${stage.name} has not started yet`}
      onClick={() => { if (canOpen) onSelect(stage.id) }}
      aria-label={`${stage.name}: ${stage.stateLabel}`}
      className={cn('flex h-8 max-w-52 shrink-0 items-center gap-1.5 rounded-lg border px-2 text-left text-xs font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring/50 max-md:h-9', STATE_STYLE[stage.state], canOpen ? 'hover:bg-muted/60' : 'cursor-not-allowed opacity-60')}
    >
      <Icon className="size-3.5 shrink-0" aria-hidden />
      <span className="truncate">{stage.name}</span>
      <StateMark state={stage.state} />
    </button>
  )
}

const Arrow = () => <ChevronRightIcon className="size-3.5 shrink-0 text-muted-foreground/60" aria-hidden />

export const FlowStrip = memo(function FlowStrip({
  columns, status, onSelect, stages = [], onStage, stagesPending = false,
}: {
  columns: FlowColumn[]; status: RunRecord['status']; onSelect: (stepId: string) => void
  /** Merge and Prod verify, after Done (empty: merging is off or the record has no merge data) */
  stages?: StageNode[]; onStage?: (id: StageNode['id']) => void
  /** the board has not loaded: a placeholder chip keeps the room the Merge stage will take */
  stagesPending?: boolean
}) {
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
              <GroupNode column={c} onSelect={onSelect} />
            ) : (
              c.nodes.map((n) => <Chip key={n.nodeId} node={n} onSelect={onSelect} />)
            )}
          </div>
        ))}
        <Arrow />
        <Endpoint label="Done" state={endState} />
        {stages.map((st) => (
          <div key={st.id} className="flex items-center gap-1.5">
            <Arrow />
            <StageChip stage={st} onSelect={(id) => onStage?.(id)} />
          </div>
        ))}
        {stagesPending && stages.length === 0 && (
          <div className="flex items-center gap-1.5" data-testid="flow-stage-skeleton" aria-hidden>
            <Arrow />
            <Skeleton className="h-8 w-24 rounded-lg max-md:h-9" />
          </div>
        )}
      </div>
    </nav>
  )
})
