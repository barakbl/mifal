// Triage of new GitHub issues (docs/triage.md): mirrors server/src/mifal/schemas/triage.py
import type { WrittenBy } from './owner'

export type TriagePriority = 'low' | 'normal' | 'high'

export interface TriageRunnerUp {
  /** a workflow id */
  board: string
  confidence: number
}

/** What Haiku suggested for a ticket (stored only when it was sure enough). */
export interface TriageSuggestion {
  board: string
  reason: string
  confidence: number
  runner_ups: TriageRunnerUp[]
  /** #622: the suggested autonomy level and why; null = unsure */
  autonomy?: 1 | 2 | 3 | null
  autonomy_reason?: string
}

/** An untriaged ticket. `suggestion` is null when none was stored. */
export interface TriageTicket {
  repo: string
  number: number
  title: string
  url: string
  author: string | null
  /** set when another author than the owner wrote it (docs/security.md) */
  written_by?: WrittenBy | null
  labels: string[]
  arrived_at: string
  suggestion: TriageSuggestion | null
}

/** A ticket triaged lately; undo works while `undo_available`. */
/** where a decision made outside the Triage page came from */
export type TriageVia = 'board' | 'run' | 'github' | 'closed'

/** GitHub's reason for closing an issue */
export type CloseReason = 'not_planned' | 'completed' | 'duplicate'

export interface CloseRequest {
  reason: CloseReason
  comment?: string | null
  duplicate_of?: number | null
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
  /** why undo is not available (null while it is) */
  undo_blocked: string | null
  /** saved with "Save & Ready": in Ready, cannot be undone */
  ready?: boolean
  /** set when the ticket was decided on the board, by a run or on GitHub (never undoable); null = the Triage page */
  via: TriageVia | null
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
  autonomy?: 1 | 2 | 3
  /** "Save & Ready": also move the ticket to Ready */
  ready?: boolean
  ok_texts?: Record<string, string>
}

/** An existing GitHub label of the repo (never a `mifal:` one). */
export interface RepoLabel { name: string; color: string }

export interface TriageFilters {
  repo?: string
  min_age_days?: number
  max_age_days?: number
}

export interface TriageSkipped { number: number; reason: string }

export interface BulkApplyResult { batch: string; applied: number[]; skipped: TriageSkipped[] }

export interface UndoBatchResult { batch: string; undone: number[]; skipped: TriageSkipped[] }

export interface TriageResult {
  number: number
  state: 'untriaged' | 'triaged'
  board: string | null
  priority: string | null
  labels: string[]
  batch: string | null
  undo_available: boolean
  seconds_left: number
  /** moved to Ready too (cannot be undone) */
  ready?: boolean
  /** the move to Ready failed: the ticket is saved in Backlog */
  ready_error?: string | null
}
