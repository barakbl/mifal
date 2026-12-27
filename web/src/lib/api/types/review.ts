import type { ProfileStatus } from './knowledge'
import type { FindingSeverity, StepStatus, TokenUsage, Verdict } from './runs'
import type { Effort } from './workflow'

// ---- phase 5: planner / research / review (docs/research-review.md) ----
export type RiskLevel = 'low' | 'medium' | 'high'
export type PlannerNext = 'code' | 'research' | 'ask' | 'deep'
/** environment: phase 6 (docs/repo-knowledge.md §6); ticket_changed: the issue's acceptance criteria changed during the run (#205) */
export type ReviewKind = 'questions' | 'verify' | 'approval' | 'environment' | 'ticket_changed' | 'overlap' | 'studio' | 'net' | 'not_done' | 'web_access' | 'screenshots' | 'no_change' | 'more_time' | 'text_changed'
export const MAX_PLANNER_QUESTIONS = 10
export interface Risk { level: RiskLevel; note: string }
/** the stricter of the Planner's level and the level from the diff, with the reason ("High: touches … The Planner said medium.") */
export interface EffectiveRisk {
  level: RiskLevel; planner_level: RiskLevel | null; diff_level: RiskLevel | null; reason: string
  mode: 'off' | 'observe' | 'enforce'
}
export interface Decision {
  id: string
  title: string
  choice: string
  alternatives: string[]
  reason: string
  risk: RiskLevel
  reversible: boolean
  kind: 'product' | 'technical'
  /** #1128: how it was made; all optional, an old run file has none of them */
  source?: 'ticket' | 'plan' | null
  question?: string
  settled_by?: 'owner' | 'coder_decides' | 'skipped' | 'planner' | null
  settled_where?: 'ticket' | 'mifal' | 'github' | 'manager' | null
  settled_by_login?: string | null
  settled_at?: string | null
  constraint?: string
  note?: string
}
/** #622: one answer a question offers (2 to 4 per question; free text is always allowed too) */
export interface QuestionOption {
  id: string
  label: string
  description: string
  /** #1474: what the answer gives and what it costs; empty or absent in an old question */
  you_get?: string
  catch?: string
}
/**
 * #622: a Planner question; an old plain string loads as a question without options. #1474: a new question also has
 * where_we_are, what, why_matters, recommended_why, reversible and change_note (all absent or empty in an old one);
 * `about` is mifal's own matching text, never shown as the question.
 */
export interface PlannerQuestion {
  id: string
  question: string
  options: QuestionOption[]
  recommended: string | null
  where_we_are?: string
  what?: string
  why_matters?: string
  recommended_why?: string
  recommended_facts?: { claim: string; part: string; quote: string }[]
  reversible?: boolean | null
  change_note?: string
  about?: string
}
/** #622: 3 decide for me (default), 2 ask when it matters, 1 ask me everything */
export type Autonomy = 1 | 2 | 3
export interface AutonomySettings { level: Autonomy }
export interface IssueAutonomy { level: Autonomy | null; effective: Autonomy }
/** `GET /runs/{ticket}/{seq}/decisions-hold`: the high-risk decisions that hold the merge at autonomy 3 */
export interface DecisionHold { pending: number; unreadable?: boolean; approved: boolean; ids: string[] }
export interface DecisionChange { id: string; new_choice: string; why: string }
export interface PlannerOutput {
  plan_md: string
  risk: Risk
  next: PlannerNext
  research_questions: string[]
  questions: PlannerQuestion[]
  toggle?: { name: string; reason: string } | null
  migration?: boolean
  migration_reason?: string
  decisions?: Decision[]
  /** #827: the Planner's advice for the Coder's model and effort (advice only) */
  coder_tip?: CoderTip | null
}
/** #832: the Coder model families an owner can pick (null = Default) */
export type ModelFamily = 'sonnet' | 'opus'
export interface ModelEffort { model: string | null; effort: string | null }
/** #832: one owner change in `run.json`; `first_step` is the Coder step it first applied to */
export interface ModelChange { at: string; by: string; from: ModelEffort; to: ModelEffort; first_step: string | null; followed_tip: boolean | null }
export interface IssueModel {
  model: ModelFamily | null
  effort: Effort | null
  effective_model: string
  effective_effort: string | null
  default_model: string
  default_effort: string | null
}
export interface IssueModelBody { model: ModelFamily | null; effort: Effort | null }
export interface ModelEstimate {
  from_usd: number | null
  to_usd: number | null
  basis: 'history' | 'price_ratio'
  from_samples: number
  to_samples: number
  cheaper: boolean
  /** the model id each number belongs to: 5.5 and 5.6 steps are never averaged together (#1349) */
  from_model?: string | null
  to_model?: string | null
}
export interface CoderTip { model: 'sonnet' | 'opus'; effort: Effort; why: string }
export interface ResearchSource { title: string; url: string }
export interface ResearchFinding { answer_md: string; sources: ResearchSource[]; confidence: 'low' | 'medium' | 'high' }
export interface ResearchItem { index: number; question: string; finding: ResearchFinding | null }
export interface Overlap { ticket: number; files: string[]; kind: 'same_change' | 'touches_same_code'; note: string }
/** #713: a host an agent asked for (`hook`: a call held by the guard) or the Planner listed (`plan`). `reason` is the agent's own words. */
export interface WebHostRequest {
  id: string
  host: string
  url: string
  tool: string
  role: string
  step_id: string | null
  node_name: string
  reason: string
  source: 'hook' | 'plan'
  status: 'open' | 'allowed_run' | 'allowed_always' | 'denied'
  /** `*.suffix` offered for "Always allow" (a host with a subdomain) */
  pattern: string | null
  created_at: string
  answered_at: string | null
}
export type WebChoiceKind = 'run' | 'always' | 'deny'
export interface WebChoice { host: string; choice: WebChoiceKind; pattern?: string | null }
/** #1473: answer first. One pick of the owner: an option id, or own words */
export interface AnswerPick { question: string; option?: string | null; text?: string | null; skipped?: boolean }
export type NotSureReason = 'unclear' | 'cant_choose' | 'dont_care'
export interface PickVoice { option: string | null; why: string; catch: string; locked_at?: string | null; late?: boolean }
export interface PickQuestion {
  id: string
  question: string
  order: string[]
  options: { id: string; label: string; you_get: string; catch: string }[]
  first: AnswerPick | null
  final: AnswerPick | null
  mifal: PickVoice | null
  assistant: PickVoice | null
  not_sure: boolean
  reason: NotSureReason | null
  not_counted: 'not_in_question' | 'missing_fact' | null
  owner_you_get: string
  differs: boolean
}
export interface PickRound {
  round: number
  state: 'first' | 'compare' | 'sent'
  assistant_state: 'open' | 'locked' | 'none'
  measured: boolean
  questions: PickQuestion[]
}
/** the stored round inside a review (the page reads `GET .../review/picks` for the full view) */
export interface ReviewPicks { round: number; state: 'first' | 'compare' | 'sent'; assistant_state: 'open' | 'locked' | 'none'; measured: boolean; questions: { id: string; order: string[]; not_sure: boolean; reason: NotSureReason | null; first: AnswerPick | null }[] }

export interface StepReview {
  kind: ReviewKind
  /** #1473: the answer round, when answer first is on for the repo */
  picks?: ReviewPicks | null
  questions: string[]
  /** #622: the same questions with their options and the recommended one (absent on old reviews) */
  question_items?: PlannerQuestion[]
  source_step: string | null
  instructions: string | null
  comment_id: number | null
  comment_at: string | null
  answers: string[]
  note: string
  answered_at: string | null
  /** GitHub login; null = answered in mifal */
  answered_by: string | null
  answer_source: 'ui' | 'github' | 'manager' | 'autonomous' | null
  closed: boolean
  /** link to the review comment on GitHub ("Reply on GitHub instead"); derived by the server when served */
  comment_url: string | null
  /** phase 6 (kind environment): check node id or SETUP_TARGET re-run on answer; diagnosis; env names to allow */
  target?: string | null
  diagnosis_md?: string | null
  env_needed?: string[]
  /** kind ticket_changed: what changed in the issue, as markdown; the answer is one of TICKET_CHANGED_CHOICES */
  change_md?: string
  /** kind overlap (#206): the tickets in flight that already do part of this one; the answer is one of OVERLAP_CHOICES */
  overlaps?: Overlap[]
  /** kind not_done (#710): why the run looks unfinished; the answer is one of NOT_DONE_CHOICES */
  reasons?: string[]
  /** kind no_change (#1243): the Coder's own reason for changing nothing; `reasons` holds the findings; the answer is one of NO_CHANGE_CHOICES */
  coder_says?: string
  /** kind not_done (#740): signals 3-4 fired ("nothing was fixed"); false = "some of the ask may be missing" */
  nothing_fixed?: boolean
  /** #713: the hosts the screen asks about (a parked Web access step, or the plan's "Web access needed") and the answers */
  web_hosts?: WebHostRequest[]
  web_choices?: WebChoice[]
}
/** `model` and `effort` are read by the `coder` choice of a "not done" review only (#1066) */
export interface AnswerReviewRequest { answers: string[]; note: string; web_choices?: WebChoice[]; model?: ModelFamily; effort?: Effort }
/** `GET /issues/{n}/review/coder-model` (#1066): what a send-back to the Coder is preset with, and the round's cost */
export interface CoderModelPreset { preset: ModelEffort; why: string; current: ModelEffort; estimate: ModelEstimate }
export interface WebAnswerRequest { answers: WebChoice[] }
export interface CloseReviewRequest { note: string }
export interface ResearchAgentRecord {
  index: number
  question: string
  status: StepStatus
  model: string | null
  effort: Effort | null
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  cost_usd: number
  tokens: TokenUsage
  num_turns: number | null
  summary: string
  error: string | null
  dir: string // "agents/01"
  sources: number
}

export type CheckStatus = 'confirmed' | 'not_confirmed' | 'unclear'
export interface FindingCheck { status: CheckStatus; reason: string; looked_at: string[] }
/** one merged finding as the "Check findings" step saw it */
export interface FindingsCheckGroup {
  id: number
  severity: FindingSeverity
  summary: string
  file: string | null
  line: number | null
  reviewers: string[]
  check: FindingCheck
}
export interface FindingsCheckReport { findings: FindingsCheckGroup[]; error: string | null }
export interface Finding {
  severity: FindingSeverity
  summary: string
  file: string | null
  line: number | null
  fix: string | null
  reviewer: string | null
  /** every reviewer that reported it once the join merged duplicates */
  reviewers?: string[]
  /** the checker's answer for a blocking finding */
  check?: FindingCheck | null
  /** what backs the claim: `path:line`, `cmd → result` or a `tr:<id>` reference */
  evidence?: string[]
  /** what happened to the finding (set by the step detail API; absent while the run may still act on it) */
  outcome?: FindingOutcome | null
  outcome_at?: string | null
  /** how many rounds in a row the reviewer raised it (1 = new) */
  raised?: number
}
export type FindingOutcome = 'fixed' | 'raised_again' | 'withdrawn' | 'open_at_delivery' | 'not_reached' | 'follow_up' | 'ticket' | 'closed' | 'duplicate_of' | 'not_confirmed'
export interface VerdictOutput {
  verdict: Verdict
  summary: string
  findings: Finding[]
  /** issue #25: repo paths read beyond the diff; absent in verdicts recorded before */
  files_read?: string[]
  /** issue #25: the coder's claims the reviewer verified, with how; absent in older verdicts */
  claims_checked?: string[]
  /** #606: the Spec review's table, one row per requirement; absent for every other reviewer and older verdicts */
  spec?: SpecRow[]
}

export type SpecVerdict = 'met' | 'partial' | 'missing' | 'cant_verify'

export interface SpecRow {
  requirement: string
  verdict: SpecVerdict
  /** `path:line`, a test name or a screenshot path */
  evidence: string[]
  why: string
  /** #953: the plan declares the requirement a stub: the issue it waits for (`#950`, "" when none); null/absent: not a stub */
  stub?: string | null
}

export interface ExploreResult {
  /** null in verify mode */
  workflow_id: string | null
  files: string[]
  /** phase 6 */
  profile_status?: ProfileStatus | null
  knowledge_items?: string[]
}

/** #1473: one question behind a Dashboard number: as shown, its answers, the reason, and what the owner chose in the end */
export interface QuestionRow {
  repo: string; ticket: string; seq: number; question_id: string; question: string; answers: string[]
  reason: string | null; first: string; final: string; why?: string
}
export interface QuestionCount { count: number; items: QuestionRow[] }
export interface QuestionNumbers {
  recommendations: {
    too_early: boolean; measured: number; same_as_mifal: QuestionCount; random_share: number | null
    before: { count: number; total: number; marked: string }
    mifal_changed_mind: QuestionCount; assistant_changed_mind: QuestionCount; kept_different: QuestionCount
    who_differed: Record<'only_owner' | 'only_mifal' | 'only_assistant' | 'all', QuestionCount>
    not_counted: QuestionCount
  }
  clarity: {
    too_early: boolean; asked: number; sentence: string
    not_sure: QuestionCount & { share: number | null; per_week: ({ week: string } & QuestionCount)[] }
    reasons: Record<'unclear' | 'cant_choose' | 'dont_care' | 'not_given', QuestionCount>
    own_words: QuestionCount; not_counted: QuestionCount
    by_shape: Record<'old' | 'new', { questions: QuestionCount; not_sure: QuestionCount; own_words: QuestionCount }>
  }
}
