// The page of an autonomous umbrella (docs/autonomous-umbrella.md, #1535): start, checks, result, log and the owner's routes.
import type { NewTask } from './chat'

export type CheckId = 'test_command' | 'base_green' | 'author_ok'
export interface StartCheck { id: CheckId; ok: boolean; reason: string; next: string; tickets: unknown[] }
export interface StartChecks { checks: StartCheck[]; workflow: string; workflow_name: string }
export interface AutonomousStartRequest {
  goal: string
  tickets?: number[]
  new_tickets?: NewTask[]
  limit_usd: number
  workflow?: string | null
  ok_texts?: Record<string, string>
}
export interface AutonomousStart {
  umbrella: number
  contract_ticket: number
  tickets: number[]
  branch: string
  limit_usd: number
  created: boolean
  warning: string | null
  run_seq: number | null
}

export type UmbrellaPhaseName = 'subs' | 'pr' | 'checks' | 'fixing' | 'your_turn' | 'merging' | 'stuck' | 'closing' | 'done' | string
export type StopReason = 'green' | 'no_progress' | 'rounds' | 'limit'
export interface ResultPromises { total: number; met: number; built: number; person: number; unchecked: number; checked_at: string | null }
export interface ResultPromise { id: string; text: string; state: string; why: string; tried: number[] }
export interface ResultPerson { id: string; text: string; check: string }
export interface ResultProblem { id: string; kind: string; title: string; detail: string; state: 'not_met' | 'not_checked' | string }
export interface ResultChange { id: string; promise: string; old_text: string; new_text: string; why: string; dropped: boolean }
export interface ResultDecision { id: string; ticket: number | null; text: string; yours: boolean }
export interface ResultAside { ticket: number; reason: string }
export interface ResultNotBuilt { ticket: number; reason: string }
export interface ResultRemark { id: string; text: string; places: string[]; reviewers: string[]; detail: string; fix: string }
export interface ResultLastCheck { usd: number | null; minutes: number | null }
export type TicketDoing = '' | 'running' | 'merging' | 'merge_failed' | 'waiting' | 'in_lane'
export interface ResultTicket {
  number: number
  title: string
  state: 'merged' | 'set_aside' | 'closed' | 'open' | string
  doing: TicketDoing
  run_seq: number | null
  estimate_usd: number
  spent_usd: number
}
/** #1585: findings counted once each over all rounds */
export interface ResultFindings { blocking: number; smaller: number }
/** #1585: the numbers of one lane. `review` = its own review, `final` = the final review in files of the lane; null = not reviewed */
export interface ResultLane {
  key: string
  number: number
  title: string
  run_seq: number | null
  steps: number
  duration_ms: number
  cost_usd: number
  coder_rounds: number
  review: ResultFindings | null
  final: ResultFindings | null
}
export interface UmbrellaResult {
  phase: UmbrellaPhaseName
  now: string
  /** the umbrella is in Backlog and nothing new starts (#1571) */
  on_hold?: boolean
  reason: StopReason | null
  summary: string
  failure: string
  round: number
  commit: string | null
  can_approve: boolean
  approve_blocked: string
  spent_usd: number
  expected_usd: number | null
  limit_usd: number | null
  promises: ResultPromises | null
  started_at: string | null
  ended_at: string | null
  pr: number | null
  pr_url: string | null
  not_met: ResultPromise[]
  person: ResultPerson[]
  problems: ResultProblem[]
  contract_changes: ResultChange[]
  decided: ResultDecision[]
  set_aside: ResultAside[]
  not_built: ResultNotBuilt[]
  base_red: string[]
  tickets: ResultTicket[]
  remarks: ResultRemark[]
  remarks_nice: number
  review_seq: number | null
  last_check: ResultLastCheck | null
  lanes: ResultLane[]
}
export type UmbrellaLogKind = 'start' | 'decided' | 'set_aside' | 'contract' | 'estimate' | 'gate' | 'limit' | 'lane'
export interface UmbrellaLogEntry { id: string | null; at: string; kind: UmbrellaLogKind; text: string; ticket: number | null; usd: number | null }
export interface UmbrellaLog {
  autonomous: boolean
  limit_usd: number | null
  spent_usd: number | null
  estimates: { ticket: number; usd: number; spent_usd: number }[]
  entries: UmbrellaLogEntry[]
}
