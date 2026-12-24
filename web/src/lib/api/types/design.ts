// Design studio (docs/design-studio.md): mirrors server/src/mifal/schemas/studio.py.
import type { FindingSeverity } from './runs'
import type { FinishGateDocs } from './design-docs'

export type StudioJobStatus = 'running' | 'succeeded' | 'failed'
/** #663: where a build / apply job is */
export type StudioJobPhase = 'starting' | 'working' | 'selfcheck' | 'screenshots' | 'done' | 'failed'

/** One short one-shot agent job of a parked design run, counted against the run budget. */
export interface StudioJob {
  id: string
  kind: string
  status: StudioJobStatus
  model: string | null
  effort?: string | null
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
  phase?: StudioJobPhase
  phase_at?: string | null
  /** when the job's trace last grew; null before its first line */
  last_activity_at?: string | null
  /** apply: how many changes were sent */
  applying?: number | null
  /** usual duration in seconds, `[low, high]`; null without history */
  typical_s?: [number, number] | null
}

/** One tool call of a job: tool and file names only (never prompt text or tool output) */
export interface JobStep {
  seq: number
  ts: string
  tool: string
  kind: 'edit' | 'read' | 'command' | 'other'
  target: string | null
  label: string
  selfcheck: boolean
}

/** `GET /issues/{n}/design/jobs/{id}/trace` */
export interface JobTracePage {
  steps: JobStep[]
  next_offset: number
  done: boolean
  counts: { edits: number; reads: number; commands: number; other: number }
  latest: JobStep | null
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
  body?: string // the design issue's body (the feature grill's starting text)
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

/** The changes list: `proposed` nobody decided yet; `approved` is what Apply sends; `rejected` turned down with a reason;
 * `carried` goes into the dev tickets */
export type PinStatus = 'proposed' | 'approved' | 'applied' | 'rejected' | 'carried'
/** who raised a change: you (a pin), a chat suggestion, a review (`ui` / `ux`) or a brief edit */
export type PinSource = 'you' | 'chat' | 'ui' | 'ux' | 'brief' | 'tester'
export type VersionKind = 'build' | 'apply' | 'restore'

/** One version of a demo option (`options/<k>/v<n>/`). */
export interface DesignVersion {
  id: string
  kind: VersionKind
  from_version: string | null
  job: string | null
  cost_usd: number
  summary: string
  /** the states the screenshot pass could not reach (overrides aside), and whether the pass ran (#664) */
  unreached: { screen: string; state: string; why: string }[]
  shots_checked: boolean
  created_at: string
}

/** Bring an idea over from another option: its files are a read-only reference for the change request. */
export interface BringFrom { option: string; version?: string | null }

/** One option's direction: a name and a sentence, editable before building. */
export interface DirectionDraft { name: string; direction: string }
export interface DirectionsProposal { options: DirectionDraft[] }
export interface StartOptionsRequest { options: DirectionDraft[] }

export interface PlannedOption { id: string; name: string; direction: string; round: number }
export interface OptionsRound { n: number; options: PlannedOption[]; brief_sha: string }
/** `GET /issues/{n}/design/options`: the rounds of options (the last is active) and the picked one. */
export interface OptionsPlan {
  rounds: OptionsRound[]
  current: number
  picked: string | null
  /** the approved brief is not the one the active round was built from */
  brief_changed: boolean
  /** the most one option's build may cost (server design_build.BUILD_LIMITS) */
  build_cap_usd: number
}

/** `GET /issues/{n}/design/options/{k}` */
export interface DesignOptionState {
  id: string
  name?: string
  direction?: string
  round?: number
  /** from an earlier round: viewable, not editable */
  archived?: boolean
  picked?: boolean
  versions: DesignVersion[]
  /** the build / apply job that is running now */
  building: StudioJob | null
  /** a job of the option is running or still ending (its self-check): no second build starts */
  finishing?: boolean
  /** the last build / apply job when it failed */
  failed: StudioJob | null
  /** the approved brief changed since the latest version was made */
  brief_changed: boolean
  /** chat suggestions still proposed */
  pending_messages: number
  /** approved changes: what Apply sends */
  approved?: number
}

/** One item of the changes list: a pin of yours, a chat suggestion or a review finding. A pin's selector is a tiny CSS subset
 * (`#id`, `tag.class`, `tag:nth-of-type(n)`). */
export interface Pin {
  id: string
  selector: string
  rx: number
  ry: number
  /** the full text, never cut */
  text: string
  status: PinStatus
  /** why it was rejected or carried; "raised again after v2" on a reopened one */
  reason: string
  created_at: string
  source: PinSource
  severity?: FindingSeverity | null
  /** where a finding is about */
  screen?: string
  state?: string
  viewport?: string
  /** the review (`r1`) a finding came from, and what the reviewer suggested */
  review?: string | null
  fix?: string
  /** the version it was raised on, and the one that applied it */
  version?: string
  applied_in?: string | null
  unverified?: boolean // applied by the designer, not verified in an after-shot (`reason` says why)
  /** how many later reviews raised the same thing again (the merge step), and their wording */
  bumps?: number
  notes?: string[]
  bring_from?: BringFrom | null
}
export interface AddPinRequest {
  selector: string; rx: number; ry: number; text: string; bring_from?: BringFrom
  /** `chat` adds a `proposed` item from a chat suggestion; the default is your own request, `approved` */
  source?: 'you' | 'chat'
  screen?: string; state?: string; viewport?: '' | '360' | 'iphone-closed' | 'iphone-open' | 'desktop'
  /** the chat message and suggestion it came from: a suggestion is added once */
  from_suggestion?: { message: string; index: number }
}
export interface PatchPinRequest { status?: 'approved' | 'proposed'; text?: string }

/** The element the person asked about in the focus view. */
export interface ChatElement {
  selector: string; text: string; label: string; screen: string; state: string
  viewport: '360' | 'iphone-closed' | 'iphone-open' | 'desktop'; theme: 'light' | 'dark'
}
/** A change the chat agent proposes: one editable line with "Add to changes". `added` is the id of the item the click made. */
export interface ChatSuggestion { text: string; screen: string; state: string; selector?: string | null; added?: string | null }
export interface ChatMessage {
  id: string; role: 'user' | 'assistant'; text: string; at: string; applied_in: string | null; bring_from?: BringFrom | null
  element?: ChatElement | null; suggestions?: ChatSuggestion[]
}
export interface ChatState { messages: ChatMessage[]; /** the budget ran out: the message was kept, not answered */ paused: boolean }
export interface ApplyRequest { version: string; note?: string }

// -- screenshots, review and the finish gate ----------------------------------------------------------------

export type ShotsStatus = 'none' | 'running' | 'ok' | 'unavailable' | 'failed'
export type ShotViewport = '360' | 'iphone-open' | 'desktop'
export type ShotTheme = 'light' | 'dark'

export interface Shot {
  screen: string
  state: string
  viewport: ShotViewport
  theme: ShotTheme
  file: string
  /** the demo showed that screen and state; false: the page as it opened */
  reached: boolean
  /** why the state was not reached: the URL used, what the page showed instead, a console error */
  why?: string
}
export interface ShotsState {
  status: ShotsStatus; error: string; shots: Shot[]; made_at: string
  /** screens / states whose shots did not reach them: a build defect (retake), not a finding */
  unreached?: { screen: string; state: string }[]
}

export type ReviewStatus = 'running' | 'done' | 'failed'
export interface ReviewerRef { agent: string; job: string | null; status: 'running' | 'succeeded' | 'failed'; error: string }
export interface ReviewInfo {
  id: string
  version: string
  status: ReviewStatus
  reviewers: ReviewerRef[]
  started_at: string
  error: string
  summaries: Record<string, string>
  /** the round's counts: new changes, repeats that bumped an item, duplicates of a rejected one that were dropped, applied
   * ones reopened, and the review before this one */
  findings?: number
  bumped?: number
  dropped?: number
  reopened?: number
  previous?: string | null
  /** `ai` (the merge job) or `fallback` (word overlap: the job failed) */
  merge?: string
  /** mifal's own notes about the demo build (an unreachable screen or state) */
  warnings?: string[]
  /** #612: the screens this round covered, the earlier round when nothing changed since it, and what the bar dropped */
  scope?: string[]
  nothing_changed?: boolean
  skipped_nice?: number
  no_shot?: number
}
export interface FinishGate extends FinishGateDocs {
  can_finish: boolean; review_version: string | null; blockers: string[]
  /** findings that need no decision and that Finish carries into the tickets */
  carried?: number
  /** states with no screenshot and no override: each blocks Finish */
  missing_shots?: { screen: string; state: string; why: string }[]
  /** "Screen · State" → the owner's reason for needing no screenshot */
  overrides?: Record<string, string>
  /** open questions of the brief with no answer: each blocks Finish */
  open_questions?: number
  unapproved?: string[] // screens that are neither approved nor not needed
}

export type ScreenStatusName = 'not reviewed' | 'has open items' | 'approved' | 'not needed'
export interface ScreenStateShots { state: string; file: string; reached: boolean; override: string }
/** One screen of the brief on the screens list (#612) */
export interface ScreenStatus {
  screen: string
  status: ScreenStatusName
  /** "changed by v3: …" after a reopen; the reasons of a not-needed screen */
  reason: string
  /** the version an approved screen was approved on (its thumbnails come from there) */
  version: string
  states: ScreenStateShots[]
  open_items: number
  review?: import('./design-review').ReviewBadgeName | null; reviewed_in?: string
}
export interface ScreensState { screens: ScreenStatus[]; version: string }
/** The answer to one open question of the brief: text, or "Coder decides" with an optional constraint. */
export interface AnswerItem { question: string; answer: string; coder_decides: boolean; constraint: string }
export interface SaveAnswersRequest { answers: AnswerItem[] }
export interface ShotOverrideRequest { screen: string; state: string; reason?: string }
/** `GET .../versions/{v}/review`: the newest review of the version, its findings (pins) and the gate */
export interface ReviewState { review: ReviewInfo | null; findings: Pin[]; gate: FinishGate; shots: ShotsState; auto?: boolean }
export type DecisionAction = 'approve' | 'reject' | 'carry' | 'reopen'
export interface DecisionRequest { action: DecisionAction; reason?: string }
export interface BulkDecisionRequest { action: DecisionAction; pin_ids: string[]; reason?: string }
export interface BulkDecisionResult { decided: Pin[]; skipped: { id: string; error: string }[] }

/** An image of the real app uploaded for the design profile. */
export interface ProfileScreenshot { id: string; name: string; bytes: number }

/** `GET /design/profile`: the repo's design profile (docs/design-studio.md). */
export interface DesignProfileState {
  exists: boolean
  status: 'missing' | 'ok' | 'neutral'
  made_at: string | null
  /** the styling files or screenshots changed since the profile was made */
  stale: boolean
  changed_files: string[]
  note: string
  summary: string
  css_bytes: number
  screenshots: ProfileScreenshot[]
  running: boolean
  error: string | null
  recognisable: boolean
  cost_usd: number
}

// -- finish: split editor, docs PR, tickets (design_finish.py) ------------------------------------------------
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
  requirements: Requirement[]; not_requirements?: import('./restated').NotRequirement[]; layout_problems?: Record<string, string[]> /* #1303: screen -> what its Layout gets wrong against the demo */; warnings?: string[]; restated?: import('./restated').Restated[]; version?: string | null // #1150 warnings: repairs; #1155 restated criteria
}
export interface FinishTicket { key: string; title: string; body: string; blocked_by: string[]; workflow: string | null; start: boolean; flows: string[]; requirements: string[]; backend?: boolean }
export interface FinishRequest {
  option: string
  version?: string | null
  tickets: FinishTicket[]
  umbrella_title?: string | null
  docs_pr: boolean; layout_overrides?: Record<string, string> // #1303: screen -> why its Layout differs from the demo on purpose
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
