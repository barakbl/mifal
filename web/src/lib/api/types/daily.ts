// The per-repo daily stand-up (docs/daily.md, schemas/daily.py).
export type DailyStatus = 'starting' | 'running' | 'summarizing' | 'summary_failed' | 'done' | 'interrupted'
export type DailyEntryKind = 'scrum_master' | 'agent_report' | 'agent_failed' | 'user' | 'system'
export type DailyItemStatus = 'proposed' | 'ticket' | 'watch' | 'dropped'

export interface DailyParticipant {
  key: string
  agent_file: string
  agent_name: string
  node_name: string
  role: string
  ticket: number | null
  title: string
  run_seq: number
  run_status: string
  in_progress: boolean
}

export interface DailyEntry {
  id: number
  at: string
  kind: DailyEntryKind
  speaker: string
  agent: string | null
  ticket: number | null
  in_progress: boolean
  text: string
  data: Record<string, unknown>
}

export interface DailyItem {
  id: string
  title: string
  body: string
  why: string
  status: DailyItemStatus
  ticket: number | null
  board: string | null
  url: string | null
}

export interface DailyState {
  status: DailyStatus
  speaking: string | null
  waiting_for: string[]
  present: number
}

/** One row of the history. */
export interface DailySummary {
  id: number
  started_at: string
  ended_at: string | null
  duration_s: number | null
  status: DailyStatus
  ended_by: string | null
  started_by: string
  participants: number
  items: number
  /** the window the "Since last daily" recap covers; null for a daily from before the recap */
  since: string | null
  until: string | null
  /** the window is the last 7 days (no daily was done within them) */
  window_capped: boolean
}

export interface DailyView extends DailySummary {
  summary: string
  error: string | null
  cost_usd: number
  participant_list: DailyParticipant[]
  entries: DailyEntry[]
  item_list: DailyItem[]
  users: Record<string, unknown>[]
  recap: DailyRecap | null
  state: DailyState
}

export interface RecapTicket {
  number: number
  title: string
  url: string | null
  detail: string
  origin: string | null
  at: string | null
  run_seq: number | null
}
export interface RecapMerged extends RecapTicket {
  pr: number | null
  total_ms: number
  cost_usd: number
  longest_phase: string | null
  longest_phase_ms: number
}
export interface RecapFailed {
  ticket: number | null
  title: string
  url: string | null
  run_seq: number
  status: string
  step: string | null
  reason: string
  at: string | null
}
export interface RecapItem {
  id: string
  title: string
  status: DailyItemStatus
  ticket: number | null
  ticket_state: string | null
  url: string | null
}
export interface RecapCounts { merged: number; failed: number; closed: number; new: number; open_items: number }
/** "Since last daily": what happened in the window (docs/daily.md). */
export interface DailyRecap {
  since: string
  until: string
  capped: boolean
  merged: RecapMerged[]
  failed: RecapFailed[]
  closed: RecapTicket[]
  new: RecapTicket[]
  items: RecapItem[]
  counts: RecapCounts
  /** failures a brain note warns about in the window, how many with the note missing, notes flagged (docs/brain.md §12) */
  brain?: RecapBrain
  /** the Challenger's numbers of the window (docs/challenger.md); all zero with the toggle off */
  challenger?: RecapChallenger
}
export interface RecapBrain { warned: number; missed: number; flagged: number }
export interface RecapChallenger { new: number; proven: number; retired: number; spent_usd: number; cap_usd: number }

export interface DailyList {
  items: DailySummary[]
  total: number
  limit: number
  offset: number
}

export interface DailyItemRequest {
  action: 'ticket' | 'watch' | 'drop'
  /** `ticket`: the board (workflow) id; null = the server picks the first active one */
  board?: string | null
  title?: string | null
  body?: string | null
}
export interface DailyPreview {
  participants: DailyParticipant[]
  running: DailySummary | null
  /** why Start is refused now; null when it can start */
  blocked: 'no_participants' | 'daily_running' | 'usage_limit' | null
  recap: DailyRecap | null
}

/** One frame of `GET /dailies/{id}/events` (docs/api/666-daily-stream/asyncapi.yaml). */
export type DailyStreamFrame =
  | { type: 'entry'; entry: DailyEntry }
  | ({ type: 'state' } & Partial<Omit<DailyState, 'status'>> & { status: DailyStatus })

/** The statuses after which the stream closes and nothing more arrives. */
export const DAILY_FINAL: readonly DailyStatus[] = ['done', 'summary_failed', 'interrupted']
export const isDailyFinal = (s: DailyStatus) => DAILY_FINAL.includes(s)
