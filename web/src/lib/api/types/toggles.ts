import type { PrRef, RunStatus } from './runs'

/** The Feature toggles card of the Production section (docs/toggles.md). Never carries a token value. */
export type TogglesSetupState = 'not_set_up' | 'ticket_open' | 'waiting_deploy' | 'cannot_connect' | 'connected'
export interface TogglesSetupTicket {
  number: number
  url: string
  state: 'open' | 'closed'
  run_status: RunStatus | null
  run_current: string[]
  pr: PrRef | null
}
export interface TogglesSetupView {
  state: TogglesSetupState
  stack: 'fastapi-sqlalchemy' | 'other'
  ticket: TogglesSetupTicket | null
  reason: string
  hint: string
  toggle_count: number | null
  admin_env: string
  smoke_env: string
  /** the variables to set in prod's environment */
  prod_env_names: string[]
  checked_at: string | null
}
/** The one copy action: the token value for one click. */
export interface TogglesSetupReveal { name: string; value: string }

// ---- feature toggles (docs/toggles.md): /api/toggles
export type ToggleState = 'off' | 'testers' | 'on'

export interface ToggleView {
  name: string
  description: string
  state: ToggleState
  ticket: number | null
  pr: number | null
  created_at: string
  changed_at: string
  changed_by: string
}

export interface HistoryEntry {
  at: string
  by: string
  from_state: ToggleState | null
  to_state: ToggleState
  description: string
}

export interface Tester {
  ip: string
  label: string
}

export interface OrphanSpec {
  ticket: number
  toggle: string | null
  reason: 'no-toggle' | 'on-14d'
}

export interface ServiceToggles {
  repo: string
  name: string
  reachable: boolean
  error: string | null
  toggles: ToggleView[]
  testers: Tester[]
  machine_ip: string | null
  ticket_specs?: number[]
  orphan_specs?: OrphanSpec[]
  cleanup_after_days?: number
}

export interface TogglesView {
  services: ServiceToggles[]
}

/** mifal's own toggles (docs/toggles.md, "mifal's own toggles"): /api/features. Only `off` and `on`. */
export interface FeatureToggle extends ToggleView {
  /** false: the code no longer declares it ("removed from code"); it can be deleted */
  declared: boolean
  /** on for 14 days or more */
  cleanup: boolean
}

export interface FeaturesView {
  toggles: FeatureToggle[]
  /** declared toggles created since the Toggles page was last opened */
  new: string[]
}

export interface TestersView {
  testers: Tester[]
  machine_ip: string | null
}

/** What `POST /api/toggles/{repo}/testers/machine` did: added, already the machine entry, listed under another label, or replaced a stale entry. */
export interface MachineIpResult extends TestersView {
  outcome: 'added' | 'unchanged' | 'listed' | 'updated'
  previous_ip: string | null
  label: string | null
}

export interface CleanupTicket {
  number: number
  url: string
}
