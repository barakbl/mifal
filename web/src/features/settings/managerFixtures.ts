// Test data for the board manager's settings: global defaults and the action catalog (as `GET /api/manager/catalog`).
import type { ChallengerSettings, ManagerCatalogEntry, ManagerDefaults, ManagerOverrides } from '@/lib/api/types'

export const MANAGER_DEFAULTS: ManagerDefaults = {
  enabled: false, levels: {}, model: 'claude-sonnet-5-5', escalation_model: 'claude-opus-5-5', effort: 'medium', escalation_effort: 'medium', review_model: 'claude-opus-5-5', review_effort: 'high', daily_cap_usd: 5,
  sweep_interval_s: 300, stuck_factor: 3, max_auto_per_cause: 2, paused: false, digest: false,
}

/** What a repo that overrides nothing sends back. */
export const NO_MANAGER_OVERRIDES: ManagerOverrides = {
  enabled: null, paused: null, digest: null, model: null, escalation_model: null, effort: null, escalation_effort: null, review_model: null, review_effort: null, daily_cap_usd: null, sweep_interval_s: null,
  stuck_factor: null, max_auto_per_cause: null, levels: {},
}

const entry = (name: string, group: string, default_level: ManagerCatalogEntry['default_level'], risky = false): ManagerCatalogEntry => ({
  name, group, description: `Does ${name}.`, undo_note: `Undo of ${name}.`, default_level, risky,
})

export const CATALOG: ManagerCatalogEntry[] = [
  entry('resume', 'Run', 'auto'),
  entry('send_back', 'Run', 'auto'),
  entry('rerun_failed_jobs', 'CI & merge', 'auto'),
  entry('cancel_run', 'Board', 'suggest', true),
  entry('close_issue', 'Follow-up', 'suggest', true),
  entry('change_setting', 'Follow-up', 'suggest', true),
  entry('answer', 'Questions', 'suggest'),
]

export const CHALLENGER_DEFAULTS: ChallengerSettings = {
  weekly_cap_usd: 25, look_max_usd: 1, model: 'claude-opus-5-5', effort: 'high', own_actions_per_week: 5, owner_cards_open_max: 3,
}
