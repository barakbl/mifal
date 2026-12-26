import type { DraftChatMessage } from './chat'
import type { SandboxHold } from './board'
import type { SmokeSuite } from './workflow'

/** the sandbox stage of a verify run: the sandbox the merged commit is smoke-tested in before prod (docs/sandbox.md) */
export interface VerifySandbox {
  name: string
  phase: 'up' | 'smoke' | 'down' | 'done'
  result: 'passed' | 'failed' | 'cannot_start' | null
  hold: SandboxHold | null
  reason: string
  checks: string[]
  log_tail: string
  url: string
  passed_sha: string
  without_sandbox: boolean
}

/** per-board autonomy of Prod verify: off = no deploy, ask = a person approves each deploy, auto = deploy at once */
export type ProdVerifyMode = 'off' | 'ask' | 'auto'
/** what a `verify` run deploys and how (RunRecord.verify) */
export interface VerifyInfo {
  sha: string
  pr: number | null
  mode: ProdVerifyMode
  suites: SmokeSuite[]
  wait_s: number
  on_failure: string | null
  awaiting_approval: boolean
  approved_at: string | null
  release: string
  url: string
  phase: 'sandbox' | 'deploy' | 'smoke' | 'outcome'
  /** the sandbox the commit goes through before prod (docs/sandbox.md); null: the repo has none */
  sandbox?: VerifySandbox | null
  toggle: string | null
  /** failure policy (docs/prod.md): the smoke pass that failed and what was done to prod */
  failed_pass: 'base' | 'feature' | null
  recovery: string | null
  rolled_back_to: string | null
  revert_pr: number | null
  fix_seq: number | null
  manual: boolean
  /** Deploy all merged: what a parked run waits for, its deploy, and "Live since ..." */
  wait_for?: string
  deploy_id?: string
  deploy_tickets?: number[]
  live_note?: string
}
export interface ProdVerifySettings {
  mode: ProdVerifyMode
  /** the workflow has a Prod verify node and the repo has `.mifal/prod/` */
  available: boolean
  paused: boolean
}

/** Production verify (docs/prod.md) */
export interface ProdResult { status: 'ok' | 'failed'; release: string; url: string; db_revision: string; summary: string; logs_hint: string | null }
export interface ProdRelease {
  at: string
  action: 'deploy' | 'rollback' | 'restore' | 'dry_run' | 'toggle'
  release: string
  sha: string | null
  db_revision: string
  result: 'ok' | 'failed'
  summary: string
  ticket: string | null
  run: number | null
}
export interface ProdStatus {
  prod: 'none' | 'configured'
  problems: string[]
  url: string | null
  setup_steps: string[]
  current: ProdResult | null
  history: ProdRelease[]
}
export interface ProdActionResult { result: ProdResult; entry: ProdRelease }
/** The production setup wizard (docs/prod.md). Env fields are variable NAMES, never values. */
export interface ProdSetupItem { key: string; label: string; why: string; how_to: string; status: 'needed' | 'answered' | 'skipped' }
export interface ProdSetupSettings {
  url: string
  toggles_base: string
  admin_token_env: string | null
  smoke_token_env: string | null
  deploy_timeout_s: number
  logs: string | null
  env_names: string[]
  write_deploy_script: boolean
}
export interface ProdSetupChatRequest { messages: DraftChatMessage[]; settings: ProdSetupSettings }
export interface ProdSetupChatResponse { reply: string; items: ProdSetupItem[]; settings: ProdSetupSettings; ready: boolean }
export interface ProdSetupApplyRequest { settings: ProdSetupSettings; overwrite?: boolean }
export interface ProdSetupApplyResult { written: string[]; env_allow: string[] }

// -- Deploy manager (docs/prod.md "Deploy manager") ---------------------------------------------

export interface DeployCommit {
  sha: string
  subject: string
  at: string
  ticket: number | null
  pr: number | null
  in_prod: boolean
  verified: boolean
}
export interface DeployTicket { number: number; title: string; sha: string; umbrella: boolean; parent: number | null; toggle_names: string[] }
export interface DeployToggle { name: string; state: string; ticket: number | null; in_release: boolean }
export type DeployWarningKind = 'unverified' | 'partial_umbrella' | 'toggle_on' | 'high_risk' | 'not_newer' | 'toggles_unavailable'
export interface DeployWarning { kind: DeployWarningKind; text: string }
export type DeployRiskLevel = 'low' | 'medium' | 'high'
/** why one commit is risky, and how to lower the risk when there is a way */
export interface DeployRisk { sha: string; why: string; mitigation: string; level: DeployRiskLevel; source: 'rule' | 'run' | 'agent' }
export interface DeploySummary { features: string[]; fixes: string[] }
/** a commit that was deployed: history only, never selectable */
export interface DeployedCommit { sha: string; subject: string; at: string; source: 'baseline' | 'deploy' | 'rollback' | 'external' | 'manual'; release: string; job: string; commits: number }
/** how a commit relates to what is live (`never older over newer`): both commits and what would be lost */
export interface DeployLiveCheck {
  relation: 'newer' | 'contained' | 'diverged' | 'unknown'
  live_sha: string | null
  live_release: string
  reason: string
  lost: { sha: string; subject: string }[]
}
export interface DeployRelease {
  commit: DeployCommit
  commits: DeployCommit[]
  tickets: DeployTicket[]
  toggles: DeployToggle[]
  toggles_available: boolean
  warnings: DeployWarning[]
  verified: boolean
  last_deployed: DeployedCommit | null
  summary: DeploySummary
  risks: DeployRisk[]
  overall_risk: DeployRiskLevel
  live_check: DeployLiveCheck
}
export type DeployAgentTask = 'summary' | 'risk' | 'diff' | 'rollback' | 'monitor'
export interface DeployFile { path: string; added: number; deleted: number }
export interface DeployAgentResult {
  task: DeployAgentTask
  reply: string
  summary: DeploySummary | null
  risks: DeployRisk[]
  overall_risk: DeployRiskLevel | null
  rollback_gaps: string[]
  monitor: string[]
  files: DeployFile[]
  patch: string
  truncated: boolean
}
export interface DeployChatMessage { role: 'user' | 'assistant'; content: string }
/** a job that uses a sandbox: `held_by` is the one holding it now, `last_job` the newest verify job */
export interface SandboxJobRef { holder: string; kind: string; sha: string; started_at: string }
/** a sandbox of the repo (`.mifal/sandbox/<name>/`, docs/sandbox.md) */
export interface SandboxView {
  name: string
  kind: 'local' | 'ssh'
  url: string
  default: boolean
  status: 'idle' | 'busy' | 'broken'
  problems: string[]
  /** the newest verify job of this sandbox, not who holds it */
  last_job: SandboxJobRef | null
  /** the job that holds the sandbox now (verify, test run or delete), or null */
  held_by: SandboxJobRef | null
  /** the last Test of the sandbox (settings list, Repair) */
  last_test?: SandboxTestResult | null
}
export interface SandboxTestResult { ok: boolean; status: 'ok' | 'failed'; summary: string; logs_hint: string | null; log_tail: string; at: string }
export interface SandboxReason { key: string; text: string }
/** where an ssh sandbox lives (#638): never a key or a password, `identity_file` is a path */
export interface SshSpec {
  host: string
  hostname: string
  user: string
  ssh_port: number | null
  identity_file: string
  remote_dir: string
  remote_port: number | null
  template: 'ssh-process' | 'ssh-compose'
  ship: 'auto' | 'git' | 'rsync'
  min_disk_mb: number
}
export interface SshAccessResult { ok: boolean; summary: string; hint: string; missing_alias: boolean }
export interface SshPrereqItem { id: string; label: string; ok: boolean; detail: string; fix: string }
export interface SshPrereqResult { ok: boolean; items: SshPrereqItem[]; summary: string }
export interface SshConfigBlock { path: string; block: string; exists: boolean }
/** a whole sandbox as the setup wizard drafts it (docs/sandbox.md) */
export interface SandboxDraft {
  name: string
  kind: 'local' | 'ssh'
  template: 'process' | 'compose'
  sandbox_sh: string
  url: string
  ready_timeout_s: number
  env: string[]
  seed_command: string
  files: Record<string, string>
  reasons: SandboxReason[]
  /** kind ssh: the host details the person typed (the agent never changes them) */
  ssh?: SshSpec | null
}
export interface SandboxSetupChatRequest { messages: DraftChatMessage[]; draft: SandboxDraft; repair?: { name: string } | null }
export interface SandboxSetupChatResponse { reply: string; draft: SandboxDraft; ready: boolean }
export interface SandboxProofJob {
  id: string
  state: 'running' | 'passed' | 'failed'
  phase: string
  summary: string
  log_tail: string
  smoke: string
  draft_hash: string
  started_at: string
}
export interface SandboxApplyResult { written: string[]; env_allow: string[]; default: boolean }
export interface DeployJob {
  id: string
  kind: 'verify' | 'deploy'
  state: 'running' | 'passed' | 'failed' | 'interrupted'
  /** sandbox | waiting (for a sandbox another job holds) | smoke | deploy | post_smoke */
  phase: string
  /** a verify: the sandbox it ran in */
  sandbox_name?: string
  sha: string
  started_at: string
  finished_at: string | null
  summary: string
  log: string
  smoke: { summary: { total: number; passed: number; failed: number }; errors: string[] } | null
  smoke_ok: boolean | null
  release: string
  rollback_suggested: boolean
  rollback_to: string | null
  rolled_back: boolean
}
export interface DeployManagerView {
  configured: boolean
  problems: string[]
  settings_link: string
  /** at least one sandbox exists */
  sandbox_configured: boolean
  sandboxes: SandboxView[]
  default_sandbox: string
  deploys_paused: boolean
  base: string
  in_prod_sha: string | null
  /** the last deployed commit (history only) and the deployments before it, newest first */
  last_deployed: DeployedCommit | null
  deployments: DeployedCommit[]
  /** the commits newer than `last_deployed`: the only ones that can be picked */
  commits: DeployCommit[]
  /** older pending commits exist that are not listed */
  more?: boolean
  job: DeployJob | null
  locked: boolean
}

// Deploy all merged (docs/prod.md): mirrors server/src/mifal/schemas/deploy_group.py
export type MergedRisk = 'low' | 'medium' | 'high'

export interface MergedTicket {
  number: number
  title: string
  seq: number
  workflow: string | null
  sha: string
  risk: MergedRisk
  wait_for: 'approval' | 'group' | 'live_unknown' | 'rolled_back'
}

export interface MergedLive {
  known: boolean
  sha: string | null
  release: string
  at: string
  reason: string
}

export interface MergedCommitRef {
  sha: string
  subject: string
}

export interface MergedRunning {
  id: string
  source: 'button' | 'auto' | 'deploy_page'
  sha: string
  tickets: number[]
  step: 'sandbox' | 'deploy' | 'smoke' | 'outcome'
  started_at: string
  link: string
}

export interface MergedFailed {
  id: string
  sha: string
  release: string
  tickets: number[]
  error: string
  link: string
  rollback_to: string | null
  toggle: string | null
  suggested_fix: number | null
}

export interface DeployMergedView {
  state: 'empty' | 'waiting' | 'running' | 'failed'
  configured: boolean
  paused: boolean
  expect: string
  base: string
  live: MergedLive
  target: { sha: string; subject: string; at: string; is_revert: boolean } | null
  relation: 'newer' | 'contained' | 'diverged' | 'unknown'
  needs_yes: boolean
  risk: MergedRisk
  tickets: MergedTicket[]
  other_commits: number
  lost: MergedCommitRef[]
  /** waiting tickets whose sandbox test failed or is on hold but whose commit is inside the target: they ship too */
  held?: MergedTicket[]
  blocked: { reason: 'paused' | 'busy' | 'revert_open'; text: string } | null
  running: MergedRunning | null
  next: number[]
  failed: MergedFailed | null
}

export type MergedAction = 'rollback' | 'toggle_off' | 'keep'
