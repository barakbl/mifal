import type { AttentionKind } from './attention'
import type { StepNodeType } from './knowledge'
import type { MergeStageRecord } from './merge'
import type { RunKind, RunStatus, StepStatus, TokenUsage } from './runs'

// ---- dashboard (GET /api/dashboard, docs/dashboard.md) ----

export interface DashStep {
  id: string
  role: string | null
  node_type: StepNodeType
  status: StepStatus
  started_at: string | null
  /** null while the step runs */
  finished_at: string | null
}
export interface DashPr { number: number; url: string; state: 'open' | 'closed' | 'merged' | null; merged_at: string | null }
export interface DashRun {
  seq: number
  kind: RunKind
  feedback_kind: 'review' | 'conflict' | 'verify' | 'checks' | 'sendback' | null
  status: RunStatus
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  waited_ms: number
  cost_usd: number
  tokens: TokenUsage
  billing: 'api' | 'subscription' | null
  error_reason: string | null
  pr: DashPr | null
  /** `verify` runs: the release that was deployed */
  release?: string | null
  steps: DashStep[]
}
export interface DashWorkflow { id: string | null; name: string; color: string }
export interface DashLane {
  key: string
  repo: string
  repo_name: string
  workflow: DashWorkflow
  explore: boolean
  issue_number: number | null
  title: string
  url: string | null
  running: boolean
  last_activity: string
  runs: DashRun[]
  /** merge stages, drawn after the runs */
  stages: MergeStageRecord[]
}
export interface DashLive { running: number; queued: number; waiting: number }
export interface DashKpiWindow {
  from: string
  to: string
  finished: number
  succeeded: number
  failed: number
  cancelled: number
  /** succeeded / (succeeded + failed) * 100; null with no succeeded or failed run */
  success_pct: number | null
  cost_usd: number
  tokens: TokenUsage
  billing_api: number
  billing_subscription: number
  prs_merged: number
  prs_closed: number
  merge_rate_pct: number | null
  median_lead_time_ms: number | null
}
export interface DashKpis { live: DashLive; current: DashKpiWindow; previous: DashKpiWindow }
export interface DashDay {
  /** local day in the request's `tz` (YYYY-MM-DD) */
  date: string
  succeeded: number
  failed: number
  cancelled: number
  other: number
  cost_usd: number
}
export interface DashBreakdownRow { key: string; label: string; count: number; cost_usd: number; duration_ms: number }
export interface DashFailureReason { reason: string; count: number }
export interface DashAttention {
  repo: string
  repo_name: string
  ticket: string
  seq: number
  issue_number: number | null
  title: string
  status: RunStatus
  reason: string | null
  at: string
  /** the attention item this row is built from (docs/attention.md) */
  kind?: AttentionKind | null
  link?: string | null
}
export interface DashReviewer {
  node_name: string
  sessions: number
  cost_usd: number
  blocking: number
  should_fix: number
  nice_to_have: number
  /** `fixed` findings plus follow-ups that became a ticket */
  accepted: number
  raised: number
  resolution_rate: number | null
  /** null when nothing was accepted */
  cost_per_accepted: number | null
  rounds: number
  rounds_changes: number
  changes_share: number | null
}
export interface DashBreakdowns {
  by_role: DashBreakdownRow[]
  by_repo: DashBreakdownRow[]
  by_board: DashBreakdownRow[]
  failure_reasons: DashFailureReason[]
  attention: DashAttention[]
  reviewers: DashReviewer[]
  /** #827: the Coder tip against what ran; empty when no run in the window has a tip */
  model_tips?: DashTipGroup[]
  /** #1308: hard on high against hard on medium against easy */
  effort_comparison?: DashEffortComparison
  model_comparison?: DashModelComparison
  /** #1382: the stronger Planner against the one that stays */
  planner_comparison?: DashPlannerComparison
}
export interface DashboardResponse {
  from: string
  to: string
  tz: string
  lanes: DashLane[]
  total_lanes: number
  /** more lanes matched than were returned */
  truncated: boolean
  kpis: DashKpis
  series: DashDay[]
  breakdowns: DashBreakdowns
}
export interface DashboardParams {
  from?: string
  to?: string
  repo?: string[]
  workflow?: string[]
  status?: string
  kind?: string
  q?: string
  reason?: string
  tz?: string
  limit?: number
}

// ---- where the time goes (GET /api/time-report, docs/dashboard.md) ----

export interface PhaseStat {
  id: string
  label: string
  /** the colour family: run | check | review | wait | merge */
  group: string
  total_ms: number
  median_ms: number
  /** of the total time of the listed tickets, 0..1 */
  share: number
  high_load_tickets: number
}
export interface TicketTime {
  repo: string
  repo_name: string
  number: number | null
  title: string
  url: string | null
  pr: number | null
  merged_at: string | null
  total_ms: number
  /** phase id → ms, only phases above 0 */
  phases: Record<string, number>
  /** phases that ran while the load average was above the core count */
  high_load: string[]
}
export interface ThroughputDay { date: string; merged: number }
export interface Throughput { days: number; merged: number; per_hour: number; per_day: number; series: ThroughputDay[] }
export interface TimeReport {
  last: number
  repos: string[]
  phases: PhaseStat[]
  tickets: TicketTime[]
  total_ms: number
  throughput: Throughput
  summary: string
}

/** One run of the Model tips section (#827) */
export interface DashTipRun {
  repo: string
  repo_name: string
  ticket: string
  seq: number
  title: string | null
  tip: string
  why: string
  ran: string | null
  coder_rounds: number
  ci_failures: number
  review_rounds: number
  cost_usd: number
  /** #832: the owner's last setting ("opus · high") and whether it equals the Planner's tip */
  owner_change?: string | null
  followed_tip?: boolean | null
  outcome: string
}
export interface DashTipGroup {
  key: 'owner_chose' | 'tip_opus_ran_sonnet' | 'tip_sonnet_ran_sonnet' | 'matched' | 'other'
  label: string
  count: number
  avg_coder_rounds: number | null
  avg_ci_failures: number | null
  avg_review_rounds: number | null
  avg_cost_usd: number | null
  runs: DashTipRun[]
}

/** #1308: one group of the effort comparison */
export interface DashEffortGroup {
  key: 'hard_high' | 'hard_medium' | 'easy'
  label: string
  runs: number
  /** older runs with no recorded effort, counted as medium */
  default_effort_runs: number
  /** at least 20 runs */
  enough: boolean
  one_round_share: number | null
  avg_coder_rounds: number | null
  median_coder_cost_usd: number | null
  median_run_cost_usd: number | null
  median_coder_ms: number | null
  median_run_ms: number | null
  failed_share: number | null
}
/** #1350: one group of the model comparison: `opus` (Opus by the tip) or `sonnet` (stays on Sonnet) */
export interface DashModelGroup {
  key: 'opus' | 'sonnet'
  label: string
  runs: number
  /** at least 10 runs */
  enough: boolean
  one_round_share: number | null
  avg_coder_rounds: number | null
  median_coder_cost_usd: number | null
  median_run_cost_usd: number | null
  median_run_ms: number | null
}
export interface DashModelComparison {
  groups: DashModelGroup[]
  /** runs left out because the ticket had its own model or effort */
  owner_excluded: number
  /** both groups have at least 10 runs */
  enough: boolean
}
export interface DashEffortComparison {
  groups: DashEffortGroup[]
  /** runs left out because the owner changed the model or effort */
  owner_excluded: number
  difference: 'not_enough' | 'more_than_chance' | 'could_be_chance'
  /** hard on high minus hard on medium, in percentage points */
  difference_points: number | null
  /** the Coder model id the numbers belong to; runs on other models are in `other_models` (#1349) */
  model?: string | null
  other_models?: DashEffortComparison[]
}
/** #1382: one group of the Planner comparison: `boosted` (Stronger Planner) or `stays` */
export interface DashPlannerGroup {
  key: 'boosted' | 'stays'
  label: string
  runs: number
  /** at least 20 runs */
  enough: boolean
  one_round_share: number | null
  avg_coder_rounds: number | null
  failed_share: number | null
  avg_planner_cost_usd: number | null
  median_planner_cost_usd: number | null
  avg_rework_cost_usd: number | null
  median_rework_cost_usd: number | null
  avg_run_cost_usd: number | null
  median_run_cost_usd: number | null
  median_run_ms: number | null
  /** runs whose drift is known */
  drift_runs: number
  /** share of the first diff's code files that the plan did not name */
  median_drift: number | null
  /** share of the drift runs with more than 25% outside the plan */
  drift_over_share: number | null
}
export interface DashPlannerSize { key: '1-3' | '4-8' | '9+'; groups: DashPlannerGroup[] }
export interface DashPlannerComparison {
  groups: DashPlannerGroup[]
  sizes: DashPlannerSize[]
  /** runs left out because the Planner already ran on Opus or at high effort */
  own_excluded: number
  difference: 'not_enough' | 'more_than_chance' | 'could_be_chance'
  /** the one-round share, stronger Planner minus stays, in percentage points */
  difference_points: number | null
  /** mean cost of the Planner, stronger minus stays (both groups enough) */
  extra_plan_cost_usd: number | null
  /** mean cost of the rework, stays minus stronger (both groups enough) */
  rework_saved_usd: number | null
}
