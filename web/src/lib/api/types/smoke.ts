import type { TogglesSetupTicket } from './toggles'

export type SmokeStatus = 'pass' | 'fail' | 'error' | 'timeout' | 'skipped'
export interface SmokeResult {
  kind: 'api' | 'flow' | 'ticket'
  name: string
  status: SmokeStatus
  duration_ms: number
  error: string | null
  /** paths relative to the step folder */
  artifacts: { screenshot: string | null; trace: string | null; har: string | null }
}
export interface SmokeSummary { total: number; passed: number; failed: number; skipped?: number }
export interface SmokePass {
  name: 'base' | 'feature' | 'single'
  toggle: string | null
  toggle_state: string | null
  results: SmokeResult[]
  summary: SmokeSummary
}
/** smoke.json written by `mifal smoke` (docs/smoke.md) */
export interface SmokeReport {
  repo: string
  base_url: string
  ticket: string | null
  toggle: string | null
  passes: SmokePass[]
  warnings: string[]
  errors: string[]
  summary: SmokeSummary
}

/** The Smoke tests card (docs/smoke.md "Getting a suite"). */
export type SmokeCardState = 'none' | 'suite' | 'invalid'
export interface SmokeLastRun {
  /** "<ticket>/<seq>" for a verify run, the timestamp id of a manual run */
  id: string
  source: 'verify' | 'manual'
  at: string
  ok: boolean
  passed: number
  failed: number
  total: number
  ticket: string | null
  seq: number | null
  step: string | null
}
export interface SmokeCardView {
  state: SmokeCardState
  ref: string
  checks: number
  flows: number
  tickets: number
  error: string
  prod_url_set: boolean
  prod_configured: boolean
  setup_ticket: TogglesSetupTicket | null
  running: { id: string; started_at: string } | null
  last_run: SmokeLastRun | null
  blocked_reason: 'deploying' | 'verify_open' | null
}
export interface SmokeRunView {
  id: string
  state: 'running' | 'done' | 'error' | 'interrupted'
  started_at: string
  finished_at: string | null
  error: string
  report: SmokeReport | null
}
