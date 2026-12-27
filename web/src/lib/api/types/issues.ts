import type { BlockerRef, BoardColumn, CheckRunResult, RunSummary } from './board'
import type { PremortemSave } from './chat'
import type { WrittenBy } from './owner'
import type { MergeStageRecord } from './merge'
import type { FindingsCheckReport, PlannerOutput, ResearchItem, StepReview, VerdictOutput } from './review'
import type { RunRecord, RunStack, StepProgressData, StepRecord, SubTicket, TraceEntry } from './runs'
import type { TriageSuggestion } from './triage'
import type { WorkflowGraph } from './workflow'

export interface IssueComment { author: string | null; body: string; created_at: string }
export interface IssueDetail {
  number: number
  title: string
  body: string
  url: string
  state: 'open' | 'closed'
  labels: string[]
  author: string | null
  /** set when another author than the owner wrote it */
  written_by?: WrittenBy | null
  assignees: string[]
  created_at: string
  updated_at: string
  comments: IssueComment[]
  runs: RunSummary[]
  blocked_by?: BlockerRef[]
  /** umbrellas (toggle on) */
  umbrella?: boolean
  parent?: number | null
  no_stack?: boolean
  stack_enabled?: boolean | null
  sub_tickets?: SubTicket[]
  /** a closed umbrella: the link to its summary comment */
  summary_url?: string | null
  merge_summary?: string | null
}

/** One sentence of the run story (built by the server from the run record). */
export interface StorySentence {
  text: string
  /** the step the sentence is about; it always exists in the record */
  step_id: string | null
  /** a page section instead of a step */
  anchor: 'merge' | null
}

export interface RunDetail {
  record: RunRecord
  /** phase 4: the run's workflow snapshot (null for explore runs) */
  workflow: WorkflowGraph | null
  columns: BoardColumn[]
  run_dir: string
  /** node id -> typical duration (ms) of a running test check; drives its progress bar */
  step_estimates?: Record<string, number>
  /** #303: step id (and `merge-tests`) -> live state of a running test step */
  step_progress?: Record<string, StepProgressData>
  /** the merge stages of this run's PR, oldest first (failed and retried ones too) */
  merge_stages: MergeStageRecord[]
  /** the run story: three or four sentences, each linking to a step; absent or empty for an old record */
  story?: StorySentence[]
  /** stacked umbrellas: the run below and the runs stacked on top */
  stack?: RunStack | null
  /** this run's ticket is an autonomous umbrella: the seq of its own run, which is its page (#1535) */
  autonomous_seq?: number | null
}

export interface DiffFileStat { path: string; additions: number; deletions: number }

export interface StepDetail {
  step: StepRecord
  output: string | null
  verdict: VerdictOutput | null
  result: CheckRunResult | null
  diff_files: DiffFileStat[] | null
  trace_lines: number
  /** phase 5 */
  planner?: PlannerOutput | null
  research?: ResearchItem[] | null
  /** User review steps; `output` is what the person is asked to read */
  review?: StepReview | null
  /** a Check findings step */
  findings_check?: FindingsCheckReport | null
}

export interface TracePage { entries: TraceEntry[]; next_offset: number; done: boolean }

/** phase 4: `workflow` is required for 'ready' (the claiming workflow) */
/** the card as the board showed it: the server refuses the move with 409 `stale` when it differs */
export interface ExpectedCard { column: string; run_seq: number | null }
export interface MoveIssueRequest { to: 'backlog' | 'ready' | 'merge' | 'triage'; workflow?: string | null; before?: number | null; expect?: ExpectedCard; confirm_replace?: boolean; keep_pr?: boolean; hold_sub_tickets?: boolean; ok_texts?: Record<string, string> }

/** What the 409 `replaces_pr` says about the PR and the last run. Only the facts the server knows are present. */
export interface ReplaceFacts {
  pr: number
  pr_url?: string
  head_sha?: string
  run?: { seq: number; status: string; failed_step?: string; reason?: string }
  typecheck?: boolean
  tests?: boolean
  ci?: 'pending' | 'success' | 'failure'
  estimate?: { duration_ms?: number; cost_usd?: number }
  recommend?: 'continue' | 'start_over'
  recommend_why?: string
}
export interface ClaimIssueRequest { workflow: string }

/** "New ticket" on the board: `start` claims it for `workflow` (lands in Ready), otherwise it stays in the Backlog */
export type ToggleMode = 'auto' | 'yes' | 'no'
export interface CreateIssueRequest {
  title: string
  body: string
  start: boolean
  workflow?: string | null
  /** "Behind a toggle": auto = the planner decides, yes / no override it */
  toggle?: ToggleMode
  /** #622: the ticket's autonomy level (null/absent = the board default) */
  autonomy?: 1 | 2 | 3 | null
  /** the Premortem risks the person added to the draft (stored with the issue) */
  premortem?: PremortemSave
}
/** `POST /issues/suggest-board`: Haiku's board for the text of a ticket that is not created yet (null: unsure) */
export interface SuggestBoardRequest { title: string; body: string }
export interface SuggestBoardResponse { suggestion: TriageSuggestion | null }
export interface UpdateIssueRequest { title: string; body: string; premortem?: PremortemSave }
export interface CreatedIssue { number: number; url: string; started: boolean; workflow: string | null }
/** `GET /issues/{n}/one-more-round`: a failed `retries_exhausted` run with an open PR can be sent back; `note` is the findings left */
export interface OneMoreRound { available: boolean; pr: number | null; note: string }
export interface RetryRequest { mode: 'scratch' | 'resume'; from_seq?: number | null; workflow?: string | null; expect?: ExpectedCard | null; confirm_replace?: boolean; ok_texts?: Record<string, string> }
/** The body of a create that made the issue but could not place or start it (a 4xx/5xx with this `reason`). */
export interface CreatedNotPlacedBody { detail: string; reason: 'created_not_placed'; number: number; url: string; board: string | null; stage?: 'assign' | 'start' }
