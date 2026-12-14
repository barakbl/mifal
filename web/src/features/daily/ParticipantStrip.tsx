import { useState } from 'react'
import { UsersIcon } from 'lucide-react'
import type { DailyEntry, DailyParticipant, DailyState } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { AgentIcon } from './AgentIcon'
import { agentStatuses, STATUS_LABEL, type AgentStatus } from './lib'

const TONE: Record<AgentStatus, string> = {
  speaking: 'border-brand bg-brand/10',
  reported: 'bg-card',
  failed: 'border-destructive/40 bg-destructive/5',
  later: 'bg-card text-muted-foreground',
}

function Chip({ p, status }: { p: DailyParticipant; status: AgentStatus }) {
  const line = `${p.ticket != null ? `#${p.ticket} · ` : ''}${STATUS_LABEL[status]}`
  return (
    <li
      data-testid={`daily-agent-${p.key}`} data-status={status} aria-current={status === 'speaking' ? 'true' : undefined}
      className={cn('flex shrink-0 items-center gap-2 rounded-full border py-1 pr-3 pl-1.5 max-md:w-full max-md:rounded-lg', TONE[status])}
    >
      <span className="grid size-7 place-items-center rounded-full bg-muted"><AgentIcon name={p.node_name} className="size-4" /></span>
      <span className="min-w-0 leading-tight">
        <span className="block truncate text-sm font-medium" title={p.node_name}>{p.node_name}</span>
        <span className="block truncate text-xs text-muted-foreground" title={line}>{line}</span>
      </span>
    </li>
  )
}

/** Who takes part and where each stands. A scrolling row on desktop; on a phone one count chip that opens the list. */
export function ParticipantStrip({ participants, entries, state }: { participants: DailyParticipant[]; entries: DailyEntry[]; state: DailyState }) {
  const [open, setOpen] = useState(false)
  const status = agentStatuses(participants, entries, state)
  const people = state.present
  const summary = `${participants.length} ${participants.length === 1 ? 'agent' : 'agents'}${people ? ` · ${people} ${people === 1 ? 'person' : 'people'}` : ''}`
  return (
    <div className="border-b bg-background" data-testid="daily-strip">
      <button
        type="button" aria-expanded={open} aria-controls="daily-agents" onClick={() => setOpen((o) => !o)} data-testid="daily-strip-toggle"
        className="flex min-h-11 w-full items-center gap-2 px-4 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 md:hidden"
      >
        <UsersIcon className="size-4" aria-hidden /> {summary}
        <span className="ml-auto text-xs text-muted-foreground">{open ? 'Hide' : 'Show'}</span>
      </button>
      <ul
        id="daily-agents" aria-label="Agents in the daily"
        className={cn('gap-2 overflow-x-auto px-4 py-2 md:flex', open ? 'flex max-h-48 flex-col overflow-y-auto' : 'hidden', 'max-md:pt-0')}
      >
        {participants.map((p) => <Chip key={p.key} p={p} status={status.get(p.key) ?? 'later'} />)}
        <li className="ml-auto hidden shrink-0 items-center gap-1.5 self-center pl-2 text-xs text-muted-foreground md:flex"><UsersIcon className="size-3.5" aria-hidden />{summary}</li>
      </ul>
    </div>
  )
}
