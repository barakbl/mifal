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
  data: { undo?: { undoable: boolean; why?: string }; undone?: number; auto?: boolean; label?: string } & Record<string, unknown>
}
