import type { AddJob } from './repo-create'
import type { RuntimeState, StepProgressData } from './runs'
import type { Effort } from './workflow'

export interface RuntimeLimits {
  agent_timeout_s: number
  agent_max_turns: number
  check_timeout_s: number
  run_max_cost_usd: number
  run_max_duration_s: number
  /** #1405: how often mifal extends a step that makes progress by itself (0 = never) */
  agent_extensions: number
}
/** null = inherit the global value */
export interface RuntimeLimitsOverride {
  agent_timeout_s: number | null
  agent_max_turns: number | null
  check_timeout_s: number | null
  run_max_cost_usd: number | null
  run_max_duration_s: number | null
  agent_extensions: number | null
}
export interface RuntimeSettings {
  repo: string | null
  base_branch: string | null
  poll_interval_s: number
  /** how often an idle repo syncs; equal to poll_interval_s = off */
  idle_poll_interval_s?: number
  max_concurrent: number
  default_model: string
  default_effort: Effort | null
  tip_effort?: 'off' | 'on' | 'compare'
  tip_model?: 'off' | 'on' | 'compare'
  planner_boost?: 'off' | 'on' | 'compare'
  limits: RuntimeLimits
  /** phase 6 */
  env_allow?: string[]
  learn_from_runs?: boolean
  /** umbrellas: stack the sub-tickets of an umbrella (default on) */
  stack_umbrellas?: boolean
  follow_up_cleanup?: boolean
  follow_up_cleanup_day?: 'mon' | 'tue' | 'wed' | 'thu' | 'fri' | 'sat' | 'sun'
  /** "Only mifal changes labels": hand edits of mifal labels on GitHub are reverted */
  labels_locked?: boolean
  local_tests?: 'everything' | 'near_change'
  agent_wall?: 'off' | 'report' | 'on'
  merge_tests?: 'local' | 'ci'
  tests_in?: 'local' | 'ci'
  reuse_agent_tests?: boolean
  answer_first?: boolean
  /** days the worktree of a finished run is kept before the cleanup removes it */
  worktree_keep_days?: number
  /** routes per run with before/after phone shots (0 = off) and seconds for each side */
  phone_audit_max_routes?: number
  phone_audit_timeout_s?: number
  shared_files?: string[]
  test_map_global_files?: string[]
}

export type SetupNeed =
  | 'no_active_workflow' | 'no_repo' | 'gh_missing' | 'gh_auth' | 'git_missing'
export interface RuntimeStatus {
  state: RuntimeState
  external_owner: string | null
  /** phase 4 */
  active_workflows: string[]
  repo: string | null
  running: number
  queued: number
  max_concurrent: number
  last_sync_at: string | null
  sync_error: string | null
  /** MIFAL_POLL_INTERVAL_S when set: the engine polls at this interval instead of the saved poll_interval_s */
  poll_interval_override_s: number | null
  needs_setup: SetupNeed[]
  /** the repo is idle: it syncs at the idle pace until something happens */
  idle?: boolean
  /** seconds between sync passes in force now */
  poll_every_s?: number | null
  /** phase 6: the repo has a profile (`.mifal/context/profile.json`); null/absent = unknown */
  has_profile?: boolean | null
  /** stacked umbrellas: umbrella number → queued sub-ticket runs that wait only for a free slot */
  waiting_for_slot?: Record<string, number>
  /** GitHub API calls in the last hour, the share answered "not modified" (%), and the budget left; null = not measured */
  github_calls_1h?: number | null
  github_not_modified_pct?: number | null
  github_remaining?: number | null
  /** #359: free GB on the repo volume and the limit below which nothing starts */
  disk_free_gb?: number | null
  disk_min_gb?: number | null
  /** #398: the Claude usage limit is in effect: when mifal resumes (ISO time) and how many runs wait for it */
  usage_limit_until?: string | null
  usage_limit_waiting?: number
}


/** Phase 3: every repo event carries `repo`; `repos` is global (registry / repo state changed). */
export type ServerEvent =
  | { type: 'board'; repo: string; workflow: string | null }
  | { type: 'runtime'; repo: string; light?: boolean }
  | { type: 'run'; repo: string; ticket: string; seq: number }
  | { type: 'step'; repo: string; ticket: string; seq: number; step: string }
  | { type: 'trace'; repo: string; ticket: string; seq: number; step: string; offset: number; agent?: number | null }
  /** #303: live counts of a running test step; the web keeps it in memory, no refetch */
  | { type: 'progress'; repo: string; ticket: string; seq: number; step: string; progress: StepProgressData }
  | { type: 'repos' }
  | { type: 'workflows'; repo: string }
  | { type: 'types' }
  /** phase 6 */
  | { type: 'knowledge'; repo: string }
  | { type: 'profile'; repo: string }
  /** phase 7 */
  | { type: 'brain'; repo: string }
  /** self-update state changed (global) */
  | { type: 'update' }
  /** the Add repo job (#1019) moved a step: refetch its folder's job */
  | { type: 'add_job'; job: AddJob }
  | { type: 'features' }
  /** the attention list changed (global): refetch `GET /api/attention` */
  | { type: 'attention' }
  /** a new GitHub issue arrived to triage (docs/triage.md): the in-app notification */
  | { type: 'triage_new'; repo: string; number: number; title: string }
  /** the triage list changed (arrival, suggestion, triage, undo) */
  | { type: 'triage'; repo: string }
  /** a daily started or changed status (docs/daily.md) */
  | { type: 'daily'; repo: string; number: number; status: string }

/** GET /api/runs/{ticket}/{seq}/phone-audit: before/after phone shots of a UI run (docs/phone-audit.md, "Reviewers") */
export interface PhoneShotPair { size: string; theme: string; before: string | null; after: string | null }
export interface PhoneRouteShots { pattern: string; area: string; shots: PhoneShotPair[] }
export interface PhoneShots {
  before_sha: string | null
  after_sha: string | null
  routes: PhoneRouteShots[]
  skipped: { pattern: string; reason: string }[]
  violations: string[]
}
