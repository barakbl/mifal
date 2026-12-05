// The board manager (docs/manager.md): its switch for the toolbar and its activity log
export interface ManagerStatus {
  enabled: boolean
  /** Pause: the manager only suggests */
  paused: boolean
  /** problems that wait for the owner's choice */
  waiting: number
}

/** One action as the settings page lists it (`GET /api/manager/catalog`) */
export interface ManagerCatalogEntry {
  name: string
  group: string
  description: string
  undo_note: string
  default_level: 'off' | 'suggest' | 'auto'
  /** `auto` only when the owner sets it: the page warns */
  risky: boolean
}

export interface ManagerEvent {
  id: number
  at: string
  kind: string
  problem_key: string | null
  ticket: number | null
  text: string
  link: string
  /** an `action` event: `undo.undoable` / `undo.why`, and `undone` (the id of the undo event) once taken back */
  data: {
    undo?: { undoable: boolean; why?: string }
    undone?: number
    auto?: boolean
    label?: string
    /** a `decision` (and the `action` of it): what the agent said and what it cost */
    model?: string
    cost_usd?: number
    analysis?: string
    options?: ManagerOptionData[]
    recommended?: number
    /** the kind of problem (the cause) */
    kind?: string
  } & Record<string, unknown>
}

export interface ManagerOptionData {
  action: string
  label: string
  why?: string
}

/** One problem the manager recorded (GET /manager/problems) */
export interface ManagerProblem {
  key: string
  kind: string
  ticket: number | null
  first_seen: string
  last_seen: string
  /** open | handling | waiting_owner | resolved | ignored */
  state: string
  auto_actions: number
  last_decision_id: number | null
  summary: string
  link: string
}

/** One UTC day of the log (GET /manager/summary) */
export interface ManagerDaySummary {
  day: string
  handled_alone: number
  waiting: number
  cost_usd: number
}

/** Filters of the log (GET /manager/events) */
export interface ManagerEventFilter {
  kind?: string
  ticket?: number
  auto?: boolean
  needs_me?: boolean
  before_id?: number
  limit?: number
}
