import type { TriagePriority, TriageSuggestion, TriageTicket, WorkflowSummary } from '@/lib/api/types'

export type Step = 'board' | 'priority' | 'labels'
export const STEPS: Step[] = ['board', 'priority', 'labels']
export const STEP_LABEL: Record<Step, string> = { board: 'Board', priority: 'Priority', labels: 'Labels' }
export const PRIORITIES: TriagePriority[] = ['low', 'normal', 'high']

/** Boards below this confidence are not listed as runner-ups (docs/triage.md). */
export const MIN_CONFIDENCE = 0.1
export const MAX_RUNNER_UPS = 2

export interface Draft {
  board: string | null
  priority: TriagePriority
  labels: string[]
}

export const percent = (c: number): string => `${Math.round(c * 100)}%`

export function confidenceWord(c: number): 'High' | 'Medium' | 'Low' {
  if (c >= 0.8) return 'High'
  if (c >= 0.5) return 'Medium'
  return 'Low'
}

/** The name of a board (workflow id), or the id itself when it is not a known board. */
export function boardName(boards: WorkflowSummary[], id: string): string {
  return boards.find((b) => b.meta.id === id)?.meta.name ?? id
}

/** Boards that can take a ticket: the active ones. */
export const activeBoards = (boards: WorkflowSummary[]): WorkflowSummary[] => boards.filter((b) => b.meta.active_version != null)

export interface BoardOption {
  id: string
  confidence: number
  /** only the top suggestion carries Haiku's reason */
  reason: string | null
}

/** The suggested board first, then at most two runner-ups above the threshold. */
export function suggestedOptions(s: TriageSuggestion | null): BoardOption[] {
  if (!s) return []
  const ups = s.runner_ups
    .filter((r) => r.confidence >= MIN_CONFIDENCE && r.board !== s.board)
    .slice(0, MAX_RUNNER_UPS)
    .map((r) => ({ id: r.board, confidence: r.confidence, reason: null }))
  return [{ id: s.board, confidence: s.confidence, reason: s.reason || null }, ...ups]
}

/** Boards for "Or another board": the active ones that are not already shown as an option. */
export function otherBoards(boards: WorkflowSummary[], shown: BoardOption[]): WorkflowSummary[] {
  const ids = new Set(shown.map((o) => o.id))
  return activeBoards(boards).filter((b) => !ids.has(b.meta.id))
}

export function draftFromTicket(t: TriageTicket): Draft {
  return { board: t.suggestion?.board ?? null, priority: 'normal', labels: [] }
}

/** The API refuses empty labels and the `mifal:` ones (they are the factory's own). */
export function validLabel(raw: string): { ok: true; label: string } | { ok: false; reason: string } {
  const label = raw.trim()
  if (!label) return { ok: false, reason: 'Type a label first.' }
  if (label.toLowerCase().startsWith('mifal:')) return { ok: false, reason: 'Labels starting with "mifal:" belong to the factory.' }
  if (label.length > 50) return { ok: false, reason: 'A label is at most 50 characters.' }
  return { ok: true, label }
}

export interface ActionLabels {
  primary: string
  primaryTip: string
  /** the board step's second button; null on the other steps */
  customise: { label: string; tip: string } | null
}

/**
 * The labels and tooltips of the action bar, in one place so the button and its tooltip cannot drift apart.
 * `accepting` = the board step with the suggested board picked: one click saves it with normal priority and no labels.
 */
export function actionLabels(step: Step, o: { accepting: boolean; isLast: boolean }): ActionLabels {
  if (step === 'board') {
    return {
      primary: o.accepting ? 'Accept & save' : 'Save',
      primaryTip: o.accepting ? 'Save the suggested board with normal priority and no labels' : 'Save this board with normal priority and no labels',
      customise: { label: 'Customise', tip: 'Set priority and labels before saving' },
    }
  }
  if (step === 'priority') return { primary: 'Next: labels', primaryTip: 'Go on to the labels', customise: null }
  return {
    primary: o.isLast ? 'Save' : 'Save & next',
    primaryTip: o.isLast ? 'Save this ticket. It is the last one' : 'Save and open the next ticket',
    customise: null,
  }
}

/** "3 days old", "5 hours old", "just arrived". */
export function ticketAge(arrivedAt: string, now: number = Date.now()): string {
  const ms = now - new Date(arrivedAt).getTime()
  if (!Number.isFinite(ms) || ms < 60_000) return 'just arrived'
  const min = Math.floor(ms / 60_000)
  if (min < 60) return `${min} min old`
  const h = Math.floor(min / 60)
  if (h < 48) return `${h} ${h === 1 ? 'hour' : 'hours'} old`
  const d = Math.floor(h / 24)
  return `${d} days old`
}

/** The tickets after `number` in the queue (the list's order, or the narrower `queue` the list passed). */
export function queueAfter(items: TriageTicket[], number: number, queue?: number[] | null): TriageTicket[] {
  const scoped = queue && queue.includes(number) ? items.filter((t) => queue.includes(t.number)) : items
  const i = scoped.findIndex((t) => t.number === number)
  return i < 0 ? [] : scoped.slice(i + 1)
}

/** "Will save: <board> · normal priority · no labels" */
export function willSave(boardLabel: string | null, d: Draft): string {
  if (!boardLabel) return 'Pick a board to save this ticket.'
  const labels = d.labels.length ? d.labels.join(', ') : 'no labels'
  return `Will save: ${boardLabel} · ${d.priority} priority · ${labels}`
}
