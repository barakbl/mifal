import type { Autonomy, RecentTriage, RepoLabel, TriageFilters, TriagePriority, TriageSuggestion, TriageTicket, WorkflowSummary } from '@/lib/api/types'
import { HttpError } from '@/lib/api/client'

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
  /** #622: the level to set; null = leave the ticket on its board's default */
  autonomy?: Autonomy | null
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
  return { board: t.suggestion?.board ?? null, priority: 'normal', labels: [], autonomy: t.suggestion?.autonomy ?? null }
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
  /** "Save & Ready": save, then move the ticket to Ready; null on the priority step (it only goes on) */
  secondary: { label: string; tip: string } | null
}

/**
 * The labels and tooltips of the action bar, in one place so the button and its tooltip cannot drift apart.
 * `accepting` = the board step with the suggested board picked: one click saves it with normal priority and no labels.
 */
export function actionLabels(step: Step, o: { accepting: boolean; isLast: boolean }): ActionLabels {
  const secondary = { label: 'Save & Ready', tip: "Save and move it to Ready now. A run starts, so it can't be undone" }
  if (step === 'board') {
    return {
      primary: o.accepting ? 'Accept & save' : 'Save',
      primaryTip: o.accepting ? 'Save the suggested board with normal priority and no labels' : 'Save this board with normal priority and no labels',
      customise: { label: 'Customise', tip: 'Set priority and labels before saving' },
      secondary,
    }
  }
  if (step === 'priority') return { primary: 'Next: labels', primaryTip: 'Go on to the labels', customise: null, secondary: null }
  return {
    primary: o.isLast ? 'Save' : 'Save & next',
    primaryTip: o.isLast ? 'Save this ticket. It is the last one' : 'Save and open the next ticket',
    customise: null,
    secondary,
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

/** Confidence below which Haiku stores no suggestion (docs/triage.md). */
export const UNSURE_THRESHOLD = 0.5
/** How long a triage can be undone (docs/triage.md, `triage.UNDO_WINDOW`). */
export const UNDO_MINUTES = 10

export type AgeId = 'any' | 'day' | 'week' | 'older-day' | 'older-week'

export const AGE_OPTIONS: { id: AgeId; label: string; params: Pick<TriageFilters, 'min_age_days' | 'max_age_days'> }[] = [
  { id: 'any', label: 'Any age', params: {} },
  { id: 'day', label: 'Last 24 hours', params: { max_age_days: 1 } },
  { id: 'week', label: 'Last 7 days', params: { max_age_days: 7 } },
  { id: 'older-day', label: 'Older than 1 day', params: { min_age_days: 1 } },
  { id: 'older-week', label: 'Older than 7 days', params: { min_age_days: 7 } },
]

export interface TriageUiFilters { repo: string | null; age: AgeId }

export function parseFilters(p: URLSearchParams): TriageUiFilters {
  const age = p.get('age')
  return { repo: p.get('repo') || null, age: AGE_OPTIONS.some((o) => o.id === age) ? (age as AgeId) : 'any' }
}

export function serializeFilters(f: TriageUiFilters): URLSearchParams {
  const p = new URLSearchParams()
  if (f.repo) p.set('repo', f.repo)
  if (f.age !== 'any') p.set('age', f.age)
  return p
}

/** The `GET /api/triage` params of the filters. */
export function toApiFilters(f: TriageUiFilters): TriageFilters {
  const out: TriageFilters = { ...(AGE_OPTIONS.find((o) => o.id === f.age)?.params ?? {}) }
  if (f.repo) out.repo = f.repo
  return out
}

export const isFiltered = (f: TriageUiFilters) => f.repo !== null || f.age !== 'any'

/** Where a ticket's triage screen lives (built by the detail screen, #505). */
export function triageTicketPath(repo: string, number: number): string {
  return `/triage/${encodeURIComponent(repo)}/${number}`
}

export const ticketKey = (t: { repo: string; number: number }) => `${t.repo}#${t.number}`

/** A ticket can be applied in bulk only with a stored suggestion. */
export const canApply = (t: TriageTicket) => t.suggestion !== null

/** The selected, applicable tickets grouped by repo (one `apply` call per repo). */
export function groupByRepo(items: TriageTicket[], selected: ReadonlySet<string>): Map<string, number[]> {
  const out = new Map<string, number[]>()
  for (const t of items) {
    if (!selected.has(ticketKey(t)) || !canApply(t)) continue
    out.set(t.repo, [...(out.get(t.repo) ?? []), t.number])
  }
  return out
}

export const pct = (c: number) => `${Math.round(c * 100)}%`

/** Whole minutes left of an undo window ending at `deadline` (ms); 0 once it passed. */
export function minutesLeft(deadline: number, now: number): number {
  return Math.max(0, Math.ceil((deadline - now) / 60_000))
}

/** The moment undo stops working for a recent ticket, from when the list was fetched. */
export const undoDeadline = (r: RecentTriage, fetchedAt: number) => fetchedAt + r.seconds_left * 1000

/** Copy for a refused undo (`reason` of the 409 body). */
export function undoErrorCopy(e: unknown): string {
  if (e instanceof HttpError) {
    const reason = (e.body as { reason?: string } | undefined)?.reason
    if (reason === 'undo_expired') return `The ${UNDO_MINUTES}-minute undo window has passed.`
    if (reason === 'moved_on') return 'The ticket has moved on (a run started or it left the board), so it cannot be undone.'
    return e.message
  }
  return e instanceof Error ? e.message : 'Undo failed.'
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`
}

/** "#1, #2, #3, #4, #5 +7 more": the first `max` numbers, then how many are left out. */
export function numberList(nums: number[], max = 5): string {
  const shown = nums.slice(0, max).map((n) => `#${n}`).join(', ')
  return nums.length > max ? `${shown} +${nums.length - max} more` : shown
}

/** exact match first, then names that start with the text, then the rest */
const rank = (name: string, q: string): number => (name.toLowerCase() === q ? 0 : name.toLowerCase().startsWith(q) ? 1 : 2)

/** The repo's labels that match `query` (case-insensitive, anywhere in the name), without `mifal:` ones and the ones already chosen. */
export function filterLabels(all: RepoLabel[], query: string, chosen: string[]): RepoLabel[] {
  const q = query.trim().toLowerCase()
  if (!q) return []
  return all
    .filter((l) => !l.name.toLowerCase().startsWith('mifal:') && !chosen.includes(l.name) && l.name.toLowerCase().includes(q))
    .sort((a, b) => rank(a.name, q) - rank(b.name, q) || a.name.localeCompare(b.name))
}

/** True when `query` names no existing label of the repo (it would create a new one on GitHub). */
export function isNewLabel(all: RepoLabel[], query: string): boolean {
  const q = query.trim().toLowerCase()
  return !!q && !all.some((l) => l.name.toLowerCase() === q)
}
