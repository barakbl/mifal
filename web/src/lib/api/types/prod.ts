import type { DraftChatMessage } from './chat'
import type { SmokeSuite } from './workflow'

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
  phase: 'deploy' | 'smoke' | 'outcome'
  toggle: string | null
  /** failure policy (docs/prod.md): the smoke pass that failed and what was done to prod */
  failed_pass: 'base' | 'feature' | null
  recovery: string | null
  rolled_back_to: string | null
  revert_pr: number | null
  fix_seq: number | null
  manual: boolean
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
