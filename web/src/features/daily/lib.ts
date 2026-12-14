import { BotIcon, CompassIcon, EyeIcon, ListChecksIcon, CodeXmlIcon, FlagIcon, type LucideIcon } from 'lucide-react'
import type { DailyEntry, DailyParticipant, DailyState } from '@/lib/api/types'

/** An icon that hints at the agent's role, from its node / role name. */
export function agentIcon(name: string): LucideIcon {
  const n = name.toLowerCase()
  if (n.includes('scrum')) return FlagIcon
  if (n.includes('review')) return EyeIcon
  if (n.includes('plan')) return ListChecksIcon
  if (n.includes('explor')) return CompassIcon
  if (n.includes('cod')) return CodeXmlIcon
  return BotIcon
}

/** "09:35" in the viewer's zone. */
export function clock(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

export type AgentStatus = 'speaking' | 'reported' | 'failed' | 'later'

/** Where each participant stands: speaking now, reported (or failed) in the transcript, or still to come. */
export function agentStatuses(participants: DailyParticipant[], entries: DailyEntry[], state: DailyState): Map<string, AgentStatus> {
  const done = new Map<string, AgentStatus>()
  for (const e of entries) {
    const status = e.kind === 'agent_report' ? 'reported' : e.kind === 'agent_failed' ? 'failed' : null
    if (status) done.set(`${e.speaker}|${e.ticket ?? ''}`, status)
  }
  const out = new Map<string, AgentStatus>()
  for (const p of participants) {
    out.set(p.key, state.speaking === p.node_name ? 'speaking' : (done.get(`${p.node_name}|${p.ticket ?? ''}`) ?? done.get(`${p.node_name}|`) ?? 'later'))
  }
  return out
}

export const STATUS_LABEL: Record<AgentStatus, string> = { speaking: 'Speaking', reported: 'Reported', failed: 'No answer', later: 'Up later' }

/** `@Agent #12` mention text of a participant. */
export const mentionOf = (p: DailyParticipant) => `@${p.node_name}${p.ticket != null ? ` #${p.ticket}` : ''}`

/** "7 min" / "1 h 5 min" since `iso`. */
export function sinceLabel(iso: string, now = Date.now()): string {
  const m = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60_000))
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`
}
