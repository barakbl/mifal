import type { ManagerEvent, ManagerProblem } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'

/** How long an automatic action stays on the card. */
export const NOTE_RECENT_MS = 3600 * 1000

export interface ManagerNoteData {
  /** the one line */
  text: string
  /** the problem the log opens on (`?problem=`) */
  problemKey: string | null
  /** open | suggests | acted */
  tone: 'looking' | 'suggests' | 'acted'
  /** the action event Undo takes back (an automatic action that can still be undone) */
  undoId: number | null
}

const isDigest = (p: ManagerProblem) => p.kind === 'digest'

/** The recommended option of the decision a problem waits on, as "Label (why)". Falls back to the problem's own summary. */
function suggestion(problem: ManagerProblem, events: ManagerEvent[]): string {
  const decision = events.find((e) => e.id === problem.last_decision_id)
  const options = decision?.data.options
  const rec = decision?.data.recommended
  const option = Array.isArray(options) && typeof rec === 'number' ? options[rec] : undefined
  if (!option) return problem.summary || 'a decision is waiting'
  const why = option.why?.trim()
  return why ? `${option.label} (${why.length > 60 ? `${why.slice(0, 59)}…` : why})` : option.label
}

/**
 * What the card of `ticket` says about the manager, or null:
 * a problem that waits for the owner ("suggests"), else an automatic action of the last hour (with Undo while it can
 * be taken back), else a problem the manager has open or is handling.
 */
export function noteFor(ticket: number, problems: ManagerProblem[], events: ManagerEvent[], now: number): ManagerNoteData | null {
  const mine = problems.filter((p) => p.ticket === ticket && !isDigest(p))
  const waiting = mine.find((p) => p.state === 'waiting_owner')
  if (waiting) return { text: `Manager suggests: ${suggestion(waiting, events)}`, problemKey: waiting.key, tone: 'suggests', undoId: null }
  const acted = events.find(
    (e) => e.kind === 'action' && e.ticket === ticket && e.data.auto === true && !e.data.undone && now - Date.parse(e.at) < NOTE_RECENT_MS,
  )
  if (acted) {
    const label = String(acted.data.label ?? acted.text).replace(/^./, (c) => c.toLowerCase())
    return {
      text: `Manager: ${label} (${formatRelative(acted.at, now)})`,
      problemKey: acted.problem_key,
      tone: 'acted',
      undoId: acted.data.undo?.undoable === true ? acted.id : null,
    }
  }
  const open = mine.find((p) => p.state === 'open' || p.state === 'handling')
  if (open) return { text: 'Manager: looking into it', problemKey: open.key, tone: 'looking', undoId: null }
  return null
}

/** The note of every ticket that has one. */
export function notesFor(problems: ManagerProblem[], events: ManagerEvent[], now: number): Map<number, ManagerNoteData> {
  const tickets = new Set<number>()
  for (const p of problems) if (p.ticket != null && !isDigest(p)) tickets.add(p.ticket)
  for (const e of events) if (e.ticket != null && e.kind === 'action') tickets.add(e.ticket)
  const out = new Map<number, ManagerNoteData>()
  for (const t of tickets) {
    const note = noteFor(t, problems, events, now)
    if (note) out.set(t, note)
  }
  return out
}
