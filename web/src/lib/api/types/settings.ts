import type { RunSummary } from './board'
import type { RuntimeLimits, RuntimeLimitsOverride, RuntimeSettings, RuntimeStatus } from './runtime'
import type { Effort, PlannerBoost, TipEffort, TipModel, WorkflowCounts } from './workflow'

// =============================================================================================
// Phase 3: multi-repo (docs/multirepo.md) — mirrors server/src/mifal/schemas.py
// =============================================================================================

export const REPO_ID_RE = /^[a-z0-9][a-z0-9-]{0,39}$/

export type TldrStyle = 'technical' | 'human'

export type ManagerLevel = 'off' | 'suggest' | 'auto'

export type ManagerEffort = 'low' | 'medium' | 'high'

/** The board manager's global defaults and, once resolved, a repo's effective values (docs/manager.md). */
export interface ManagerDefaults {
  enabled: boolean
  /** per action; an action not listed has its default (see the catalog) */
  levels: Record<string, ManagerLevel>
  model: string
  escalation_model: string
  /** how hard each model thinks: low, medium or high */
  effort: ManagerEffort
  escalation_effort: ManagerEffort
  /** decides a problem whose run waits at a User review, after the first model's opinion */
  review_model: string
  review_effort: ManagerEffort
  /** the agent's budget per UTC day and repo, in USD */
  daily_cap_usd: number
  sweep_interval_s: number
  stuck_factor: number
  max_auto_per_cause: number
  /** Pause: the manager only suggests */
  paused: boolean
  /** one inbox and Telegram message a day with what the manager handled (off by default) */
  digest?: boolean
  /** the harness review may offer "Report to mifal" (on by default; set in config.yaml) */
  report_misses?: boolean
}

/** A repo's overrides of `ManagerDefaults`: null (or an action not listed) inherits. */
export interface ManagerOverrides {
  enabled?: boolean | null
  levels?: Record<string, ManagerLevel>
  model?: string | null
  escalation_model?: string | null
  effort?: ManagerEffort | null
  escalation_effort?: ManagerEffort | null
  review_model?: string | null
  review_effort?: ManagerEffort | null
  daily_cap_usd?: number | null
  sweep_interval_s?: number | null
  stuck_factor?: number | null
  max_auto_per_cause?: number | null
  paused?: boolean | null
  digest?: boolean | null
  report_misses?: boolean | null
}

/** The Challenger's global budget and limits (docs/challenger.md). */
export interface ChallengerSettings {
  weekly_cap_usd: number
  look_max_usd: number
  model: string
  effort: Effort
  own_actions_per_week: number
  owner_cards_open_max: number
}

export interface GlobalSettings {
  /** the board manager's defaults for every repo (off by default) */
  manager: ManagerDefaults
  /** the Challenger's budget and limits (behind the mifal-1204-challenger toggle) */
  challenger: ChallengerSettings
  lab?: { hours: string; pdf_dir?: string } // the Lab's hours (docs/lab.md): local time, HH:MM-HH:MM, '' = always
  poll_interval_s: number
  /** cap on concurrently running runs across every repo */
  max_concurrent_total: number
  /** check scripts (test suites, builds) running at once across every repo on this machine */
  max_concurrent_checks: number
  /** minutes the Run tests step waits for the baseline run on the base commit */
  baseline_timeout_min?: number
  default_model: string
  default_effort: Effort | null
  /** #1308 */
  tip_effort?: TipEffort
  tip_model?: TipModel // #1350
  planner_boost?: PlannerBoost // #1382
  limits: RuntimeLimits
  /** phase 6: the post-run retro proposes learnings */
  learn_from_runs: boolean
  /** read by `mifal serve` at start (restart needed) */
  host: string
  port: number
  /** self-update of mifal's own checkout (docs/self-update.md) */
  self_update: SelfUpdateMode
  self_update_interval_s: number
  /** chat integrations (docs/chat.md); the bot token and allow-list live in the env, not here */
  chat: ChatSettings
  /** the board merge manager; off by default (it merges PRs on GitHub) */
  merge_manager: boolean
  /** the style of the TL;DR summary the built-in tldr skill adds to chat replies; technical by default */
  tldr_style?: TldrStyle
  /** kill switch: while on, no verify run deploys; runs wait before the deploy */
  pause_deploys?: boolean
  /** this machine's name when several mifal nodes share a repo; '' = one node, no claiming */
  node_name: string
  /** issue authors (GitHub login or email) whose Ready tasks a node takes by itself */
  auto_take_authors: string[]
}

export interface ChatSettings {
  telegram_enabled: boolean
  /** push a message to every allowed chat when an attention item of this kind appears (docs/chat.md) */
  notify_question: boolean
  notify_environment: boolean
  notify_run_failed: boolean
  notify_merge_failed: boolean
  notify_needs_review: boolean
  notify_base_red: boolean
  notify_usage_limit: boolean
}

export type ChatServiceState = 'disabled' | 'running' | 'missing_token' | 'error'

export interface ChatServiceStatus {
  name: string
  enabled: boolean
  state: ChatServiceState
  token_configured: boolean
  allowed_count: number
  error: string | null
  /** "@username", once `POST /api/chat/reload` has tested the connection */
  bot_username?: string | null
  /** ISO time of the last successful call */
  last_ok_at?: string | null
  /** seconds Telegram asked us to wait (rate limit) */
  retry_after_s?: number | null
}

/** `GET /api/chat/status`: never carries the token or the allowed ids */
export interface ChatStatus {
  services: ChatServiceStatus[]
  env_file: string
  token_env: string
  allowed_env: string
}

export type SelfUpdateMode = 'off' | 'notify' | 'auto'

export interface UpdateCommit {
  sha: string
  subject: string
}

/** `GET /api/update` */
export interface UpdateState {
  status: 'unavailable' | 'up_to_date' | 'available' | 'blocked' | 'waiting' | 'applying' | 'failed' | 'done'
  mode: SelfUpdateMode
  reason: string | null
  /** blocked: not_on_base | dirty | local_commits | manual_deps */
  blocker: string | null
  /** blocked (manual_deps): the command to run by hand */
  command: string | null
  behind: number
  commits: UpdateCommit[]
  current: string | null
  target: string | null
  needs_restart: boolean
  needs_reload: boolean
  /** steps still in flight while the update waits (parked runs are not counted) */
  running: number
  /** merge stages still running while the update waits */
  merging: number
  step: string | null
  error: string | null
  /** one per server process: a change means the restarted server is up */
  boot_id: string | null
}

export type { RuntimeLimitsOverride } from './runtime'

/** `runtime:` in <repo>/.mifal/config.yaml; every null inherits */
export interface RepoSettings {
  repo: string | null
  base_branch: string | null
  /** null = 3 */
  max_concurrent: number | null
  default_model: string | null
  /** phase 5: null = inherit */
  default_effort: Effort | null
  /** #1308: null = inherit */
  tip_effort?: TipEffort | null
  /** #1350: null = inherit */
  tip_model?: TipModel | null
  planner_boost?: PlannerBoost | null // #1382: null = inherit
  limits: RuntimeLimitsOverride
  /** phase 4: null = first active `dev` workflow */
  default_workflow: string | null
  /** phase 6: env var names passed to agents and checks (values never leave the server) */
  env_allow: string[]
  /** phase 6: null = inherit */
  learn_from_runs: boolean | null
  /** umbrellas: null = inherit (on) */
  stack_umbrellas?: boolean | null
  /** weekly follow-up cleanup ticket: null = inherit (on) */
  follow_up_cleanup?: boolean | null
  /** its weekday: null = inherit (Monday) */
  follow_up_cleanup_day?: 'mon' | 'tue' | 'wed' | 'thu' | 'fri' | 'sat' | 'sun' | null
  /** null = inherit (off) */
  labels_locked?: boolean | null
  /** "Local tests": null = inherit (everything) */
  local_tests?: 'everything' | 'near_change' | null
  /** #1472: the wall around the programs agents start; null = inherit (report) */
  agent_wall?: 'off' | 'report' | 'on' | null
  merge_tests?: 'local' | 'ci' | null
  tests_in?: 'local' | 'ci' | null
  reuse_agent_tests?: boolean | null
  /** #1473: questions are answered first, the picks of mifal and the assistant come after; null = inherit (off) */
  answer_first?: boolean | null
  /** the board manager's overrides (docs/manager.md): null or an unlisted action inherits the global value */
  manager?: ManagerOverrides
  /** "Ask me to approve" for brain notes: null = inherit (everything) */
  brain_approval?: 'everything' | 'decisions' | 'auto' | null
  /** null = inherit (3 days) */
  worktree_keep_days?: number | null
  /** null = inherit (6 routes; 0 = no phone shots) */
  phone_audit_max_routes?: number | null
  /** null = inherit (240 seconds for each of the before and after shots) */
  phone_audit_timeout_s?: number | null
  /** null = inherit (180 seconds) */
  idle_poll_interval_s?: number | null
  /** issue #249: globs of shared files a change should draw attention to */
  shared_files?: string[]
  /** issue #255: globs of files whose change makes the test map select every test; empty = the defaults */
  test_map_global_files?: string[]
  /** issue #709: hosts the planner and coder may read (GET only); stored as `web_access:` in config.yaml; absent = untouched */
  web_access?: WebAccessSettings
  /** the publish workflow (docs/publish.md); absent = the defaults (site, `public`, no URL) */
  publish?: PublishSettings
}

export interface PublishSettings {
  mode: 'site' | 'download'
  dir: string
  base_url: string | null
}

/** `GET /publish/settings`: what the settings come to, and why it is a download */
export interface PublishSettingsView {
  settings: PublishSettings
  effective_mode: 'site' | 'download'
  reason: string | null
}

/** `GET /issues/{n}/shots`: whether the ticket has built shots to publish */
export interface ShotsInfo {
  available: boolean
  count: number
  folder: string | null
  target: string
}

/** `POST /publish/report` with `publish: true` (docs/publish.md, "Chat reports"), `POST /issues/{n}/shots/publish` */
export interface PublishCreated {
  id: string
  issue: number
  target: string
  url: string | null
}

export interface WebAccessSettings {
  /** exact hosts or `*.suffix`; grows with "Always allow for this repo" */
  domains: string[]
  roles: Array<'planner' | 'coder'>
  /** #713: an unknown host becomes a request for the owner (false: refused, the run fails at step end) */
  ask?: boolean
  hold_minutes?: number
  /** the built-in docs and registries list */
  builtin?: boolean
  /** hosts added through approvals: when and from which ticket */
  added?: Array<{ host: string; at: string; ticket: string }>
}

export interface RepoSettingsView {
  overrides: RepoSettings
  /** global ⊕ overrides: what the engine uses */
  effective: RuntimeSettings
  /** the manager's settings, global ⊕ overrides */
  manager: ManagerDefaults
  /** "Tests after a rebase" when the repo sets none: ci for a repo with CI, else local */
  merge_tests_default: 'local' | 'ci'
  /** why: "this repo has CI", "the merge rules require checks", "this repo has no CI" */
  merge_tests_reason: string
  tests_in_default: 'local' | 'ci'
  tests_in_reason: string
}

export type RepoState = 'ok' | 'missing' | 'not_git'

export interface RepoCounts {
  backlog: number
  ready: number
  running: number
  failed: number
  /** done with an open PR: always needs_review + merging + merge_failed */
  in_review: number
  needs_review?: number
  merging?: number
  merge_failed?: number
  done: number
  /** phase 5: waiting in User review */
  review: number
}

export interface RepoSummary {
  id: string
  name: string
  path: string
  github: string | null
  position: number
  added_at: string
  state: RepoState
  state_detail: string | null
  /** null when not ok or the runtime is disabled */
  runtime: RuntimeStatus | null
  counts: RepoCounts
  /** queued/running runs, newest first, ≤5 */
  live: RunSummary[]
  /** phase 4: per active workflow */
  workflows: WorkflowCounts[]
  /** brain notes + raw entries waiting for review (nav badge) */
  knowledge_pending?: number
  /** items of this repo in the attention list */
  attention?: number
}

export interface RepoList {
  repos: RepoSummary[]
  last_repo: string | null
  running_total: number
  max_concurrent_total: number
}

export interface RepoConflict { kind: 'path' | 'github'; repo_id: string }

export interface PathInspection {
  input: string
  path: string
  exists: boolean
  is_dir: boolean
  is_git: boolean
  git_root: string | null
  github: string | null
  suggested_id: string | null
  suggested_name: string | null
  has_mifal: boolean
  conflict: RepoConflict | null
  /** why it can't be added as-is (null = addable) */
  error: string | null
}

export interface PathEntry { name: string; path: string; display: string; is_git: boolean }
export interface PathCompletion { prefix: string; entries: PathEntry[] }

/** Sandboxed folder browser (`/api/fs/browse|mkdir|verdict`); mirrors server/src/mifal/schemas/fs_browse.py. */
export interface Crumb { name: string; path: string }
export interface FolderRef { path: string; display: string }
export interface Shortcut { label: string; path: string; kind: 'home' | 'last_repo' | 'repo_parent' | 'last_parent' }
export interface FolderEntry {
  name: string; path: string; display: string; is_git: boolean; github: string | null
  /** set when a registered repo lives in this folder */
  repo_id: string | null
}
export interface FolderListing {
  path: string; display: string
  /** null at the home folder */
  parent: FolderRef | null
  breadcrumbs: Crumb[]; shortcuts: Shortcut[]; entries: FolderEntry[]
  /** hidden folders left out (0 when show_hidden is on) */
  hidden_count: number
}
export interface MkdirResult { path: string; display: string }
export type FolderVerdictKind = 'ready' | 'empty' | 'files_no_git' | 'git_no_remote' | 'inside_repo' | 'added'
export interface FolderVerdict {
  path: string; display: string; verdict: FolderVerdictKind; is_git: boolean; github: string | null
  repo_id: string | null; repo_name: string | null
  /** `inside_repo`: the top folder of the repository */
  top: FolderRef | null
}

export interface AddRepoRequest { path: string; id?: string | null; name?: string | null; explore: boolean }
export interface AddRepoResult { repo: RepoSummary; explore_run: RunSummary | null; notes: string[] }
export interface UpdateRepoRequest { id?: string; name?: string; path?: string; position?: number }
