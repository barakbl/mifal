// The umbrella run, the flight inspector (#828): mirrors server/src/mifal/schemas/inspector.py.

export interface InspectorEvidence { files: string[]; contract: string; plan_ref: string }

export interface InspectorNote {
  id: string
  at: string
  sibling: number
  source: number | null
  cause: string
  text: string
  why: string
  evidence: InspectorEvidence
  comment_id: number | null
  delivered: string
  /** delivered | pending (suggested, waits for a click) | hidden (undone) */
  state: string
  event_id: number | null
}

export interface InspectorSkipped { at: string; what: string; why: string }

/** A `note_sibling` event of the manager log: the action itself, its reason and its Undo state. */
export interface InspectorAction {
  id: number
  at: string
  text: string
  ticket: number | null
  kind: string
  why?: string
  auto?: boolean
  undone?: number | null
  undo?: { undoable: boolean; why?: string }
}

/** A pause or re-plan the inspector suggested (#829): waits for the owner, was approved (with its result) or dismissed. */
export interface InspectorSuggestion {
  key: string
  kind: 'pause' | 'replan' | 'run_as_one'
  sibling: number
  source: number | null
  cause: string
  reason: string
  evidence: string[]
  state: 'waiting' | 'approved' | 'dismissed'
  at: string
  result: string
  /** the manager event of the approval: its Undo */
  event_id: number | null
  undone: boolean
  /** run as one: the repo's CI would not run on PRs into the integration branch (#954) */
  ci_warning?: string | null
}

/** What a sub-ticket's card shows while a suggestion waits: "Inspector suggests pause" / "…re-plan", linking to the umbrella run. */
export interface CardSuggestion { kind: 'pause' | 'replan' | 'run_as_one'; umbrella: number; key: string; link: string }

export interface InspectorView {
  run: number | null
  /** run as one (#830): the mode, the phase of an integrated umbrella and its branch */
  mode?: 'separate' | 'integrated'
  phase?: string | null
  branch?: string | null
  parked: boolean
  pending_events: number
  map_md: string
  journal_md: string
  notes: InspectorNote[]
  suggestions: InspectorSuggestion[]
  skipped: InspectorSkipped[]
  actions: InspectorAction[]
}
