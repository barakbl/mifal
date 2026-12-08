// Triage of new GitHub issues (docs/triage.md): mirrors server/src/mifal/schemas/triage.py
export type TriagePriority = 'low' | 'normal' | 'high'

export interface TriageRunnerUp {
  /** a workflow id */
  board: string
  confidence: number
}

export interface TriageSuggestion {
  board: string
  reason: string
  confidence: number
  runner_ups: TriageRunnerUp[]
}

/** An untriaged ticket. `suggestion` is null when none was stored. */
export interface TriageTicket {
  repo: string
  number: number
  title: string
  url: string
  author: string | null
  labels: string[]
  arrived_at: string
  suggestion: TriageSuggestion | null
}

export interface RecentTriage {
  repo: string
  number: number
  title: string
  board: string | null
  priority: string | null
  labels: string[]
  triaged_at: string
  batch: string | null
  undo_available: boolean
  seconds_left: number
  undo_blocked: string | null
}

export interface TriageList {
  untriaged_count: number
  items: TriageTicket[]
  recent: RecentTriage[]
}

export interface TriageRequest {
  board: string
  priority: TriagePriority
  labels: string[]
}

export interface TriageResult {
  number: number
  state: 'untriaged' | 'triaged'
  board: string | null
  priority: string | null
  labels: string[]
  batch: string | null
  undo_available: boolean
  seconds_left: number
}
