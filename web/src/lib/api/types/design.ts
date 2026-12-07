// Design studio (docs/design-studio.md): mirrors server/src/mifal/schemas/studio.py.

export type StudioJobStatus = 'running' | 'succeeded' | 'failed'

/** One short one-shot agent job of a parked design run, counted against the run budget. */
export interface StudioJob {
  id: string
  kind: string
  status: StudioJobStatus
  model: string | null
  started_at: string
  ended_at: string | null
  duration_ms: number | null
  cost_usd: number
  cap_usd: number
  num_turns: number | null
  prompt_file: string | null
  output_file: string | null
  error: string | null
  /** a build / apply / chat job of a demo: its option and the version it writes or talks about */
  option?: string | null
  version?: string | null
}

export interface DemoOption { id: string; versions: string[] }

/** `GET /issues/{n}/design` */
export interface StudioState {
  ticket: string
  seq: number
  status: string
  stage: string
  budget_usd: number
  spent_usd: number
  remaining_usd: number
  /** the budget is used up: the studio is paused until it is raised */
  paused: boolean
  jobs: StudioJob[]
  options: DemoOption[]
  /** the design issue's title */
  title?: string
}

export interface RaiseBudgetRequest { budget_usd: number }

/** `GET/PUT /issues/{n}/design/brief` and the answer of approve */
export interface BriefState {
  markdown: string
  has_ui: boolean
  /** the saved brief is the one posted on the issue */
  approved: boolean
  comment_url: string | null
  /** demos exist: an edit is a change request for the editing stage */
  demos_exist: boolean
}
export interface SaveBriefRequest { markdown: string; has_ui: boolean }

export type PinStatus = 'open' | 'resolved' | 'applied' | 'lost'
export type VersionKind = 'build' | 'apply' | 'restore'

/** One version of a demo option (`options/<k>/v<n>/`). */
export interface DesignVersion {
  id: string
  kind: VersionKind
  from_version: string | null
  job: string | null
  cost_usd: number
  summary: string
  /** brief screens / states the demo does not mark: shown, not a failure */
  warnings: string[]
  created_at: string
}

/** `GET /issues/{n}/design/options/{k}` */
export interface DesignOptionState {
  id: string
  versions: DesignVersion[]
  /** the build / apply job that is running now */
  building: StudioJob | null
  /** the last build / apply job when it failed */
  failed: StudioJob | null
  /** the approved brief changed since the latest version was made */
  brief_changed: boolean
  pending_messages: number
}

/** A comment on a spot of a demo version; its selector is a tiny CSS subset (`#id`, `tag.class`, `tag:nth-of-type(n)`). */
export interface Pin {
  id: string
  selector: string
  rx: number
  ry: number
  text: string
  status: PinStatus
  reason: string
  carried_from: string | null
  created_at: string
}
export interface AddPinRequest { selector: string; rx: number; ry: number; text: string }
export interface PatchPinRequest { status?: 'open' | 'resolved'; text?: string }

export interface ChatMessage { id: string; role: 'user' | 'assistant'; text: string; at: string; applied_in: string | null }
export interface ChatState { messages: ChatMessage[]; /** the budget ran out: the message was kept, not answered */ paused: boolean }
export interface ApplyRequest { version: string; note?: string }
