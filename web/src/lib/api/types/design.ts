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
