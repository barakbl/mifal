// Design studio, the Finish step (docs/design-studio.md): the split editor, the docs PR and the tickets. Mirrors
// server/src/mifal/design_finish.py.
export interface SplitScreen { screen: string; state: string }
export type FlowKind = 'navigate' | 'open' | 'back' | 'queue'
/** One transition of the demo (`flows.json`): clicking `from.element` on `from` leads to `to`. */
export interface Flow {
  id: string
  from: { screen: string; state: string; element: { selector: string; label: string } }
  to: { screen: string; state: string }
  kind: FlowKind
  /** the scan was not sure: the owner confirms it */
  ambiguous: boolean
  note: string
}
export type RequirementKind = 'screen' | 'state' | 'constraint' | 'data' | 'flow' | 'carry'
/** One item of the brief (`spec.json`): every requirement belongs to exactly one ticket. */
export interface Requirement {
  id: string
  text: string
  kind: RequirementKind
  screen: string | null
  state: string | null
  source: string
  ticket: string | null
  verify: 'screenshot' | 'e2e' | 'unit' | 'manual'
}
export interface SplitDraft {
  key: string
  title: string
  body: string
  blocked_by: string[]
  screens: SplitScreen[]
  workflow: string | null
  start: boolean
  /** the ids of the transitions this ticket wires */
  flows: string[]
  /** the ids of the requirements this ticket owns */
  requirements: string[]
}
export interface SplitProposal {
  tickets: SplitDraft[]
  umbrella_title: string
  /** `docs/design/<issue>-<slug>/` */
  design_path: string
  has_ui: boolean
  /** the files the docs PR would add, relative to `design_path` */
  files: string[]
  /** the one-ticket fallback: the agent failed or the budget is used up */
  fallback: boolean
  paused: boolean
  workflows: string[]
  default_workflow: string | null
  no_spec_review?: string[]
  /** the demo's screen -> screen transitions (empty for a design of one screen) */
  flows: Flow[]
  flows_note: string
  /** every item of the brief with an id (`spec.json`) */
  requirements: Requirement[]; warnings?: string[]; restated?: import('./restated').Restated[]; version?: string | null // #1150 warnings: repairs; #1155 restated criteria
}
export interface FinishTicket { key: string; title: string; body: string; blocked_by: string[]; workflow: string | null; start: boolean; flows: string[]; requirements: string[] }
export interface FinishRequest {
  option: string
  version?: string | null
  tickets: FinishTicket[]
  umbrella_title?: string | null
  docs_pr: boolean
}
export interface FinishRef { number: number; url: string }
export interface FinishResultItem { key: string; number: number | null; url: string; started: boolean; error: string | null; warning: string | null }
export interface FinishResult {
  pr: FinishRef | null
  items: FinishResultItem[]
  umbrella: FinishRef | null
  umbrella_error: string | null
  notes_written: number
  closed: boolean
  errors: string[]
}
