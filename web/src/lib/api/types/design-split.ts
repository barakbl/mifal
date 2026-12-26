// Design studio: the split editor, docs PR and tickets of Finish (design_finish.py).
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
export type RequirementKind = 'screen' | 'state' | 'constraint' | 'data' | 'flow' | 'carry' | 'layout'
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
  /** about the split itself: no ticket owns it, Finish checks it (#1503) */
  split_check?: boolean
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
  requirements: string[]; backend?: boolean // backend: no screen, the screen and layout checks skip it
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
  requirements: Requirement[]; not_requirements?: import('./restated').NotRequirement[]; layout_problems?: Record<string, string[]> /* #1303: screen -> what its Layout gets wrong against the demo */; warnings?: string[]; restated?: import('./restated').Restated[]; version?: string | null // #1150 warnings; #1155 restated criteria
  /** #1416: what mifal repaired by itself and layout checks that never block (shown folded) */
  notes?: string[]
  /** #1416: a hash of the brief and the review's changes when the list was made; Finish refuses the list once they differ */
  fingerprint?: string
}
export interface FinishTicket { key: string; title: string; body: string; blocked_by: string[]; workflow: string | null; start: boolean; flows: string[]; requirements: string[]; backend?: boolean }
export interface FinishRequest {
  option: string
  version?: string | null
  tickets: FinishTicket[]
  umbrella_title?: string | null
  docs_pr: boolean; layout_overrides?: Record<string, string> // #1303: screen -> why its Layout differs from the demo on purpose
  /** #1416: `SplitProposal.fingerprint` of the list on screen */
  fingerprint?: string | null
}
/** #1416: one thing that stops Finish (`POST .../design/split/check`); `suggest` is the key of the ticket to give the requirement to. */
export type BlockerKind = 'split' | 'state' | 'flow' | 'owner' | 'scope' | 'criteria' | 'layout' | 'facts' | 'restated' | 'screenshots'
export interface SplitBlocker {
  kind: BlockerKind
  message: string
  ticket: string
  requirement: string
  flow: string
  screen: string
  criterion: string
  suggest: string
}
export interface SplitCheck { stale: boolean; blockers: SplitBlocker[]; restated: import('./restated').Restated[] }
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
