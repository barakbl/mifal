import type { RuntimeSettings } from '@/lib/api/types'

/** Models offered in the select; anything else is a "custom" model id. */
export const MODEL_PRESETS = [
  { value: 'claude-sonnet-5-5', label: 'Claude Sonnet 5.5', note: 'default' },
  { value: 'claude-opus-5-5', label: 'Claude Opus 5.5', note: 'most capable' },
  { value: 'claude-haiku-5-5', label: 'Claude Haiku 5.5', note: 'fastest' },
] as const
export const CUSTOM_MODEL = 'custom'

/** Server field bounds (schemas.py RuntimeSettings / RuntimeLimits). */
export const BOUNDS = {
  poll_interval_s: { min: 5, max: 3600 },
  max_concurrent: { min: 1, max: 10 },
  agent_timeout_s: { min: 30, max: 86400 },
  agent_max_turns: { min: 1, max: 1000 },
  check_timeout_s: { min: 5, max: 86400 },
  run_max_cost_usd: { min: 0, max: 1000 }, // exclusive minimum
  run_max_duration_s: { min: 60, max: 7 * 86400 },
} as const

export const REPO_RE = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/

/** Everything the form edits, as strings (what the inputs hold) except the model choice. */
export interface SettingsForm {
  repo: string
  base_branch: string
  poll_interval_s: string
  max_concurrent: string
  /** a preset id or CUSTOM_MODEL */
  model_choice: string
  custom_model: string
  agent_timeout_min: string
  agent_max_turns: string
  check_timeout_min: string
  run_max_cost_usd: string
  run_max_duration_h: string
}

export type FormErrors = Partial<Record<keyof SettingsForm, string>>

const trim2 = (n: number) => String(Number(n.toFixed(2)))

export function toForm(s: RuntimeSettings): SettingsForm {
  const preset = MODEL_PRESETS.some((m) => m.value === s.default_model)
  return {
    repo: s.repo ?? '',
    base_branch: s.base_branch ?? '',
    poll_interval_s: String(s.poll_interval_s),
    max_concurrent: String(s.max_concurrent),
    model_choice: preset ? s.default_model : CUSTOM_MODEL,
    custom_model: preset ? '' : s.default_model,
    agent_timeout_min: trim2(s.limits.agent_timeout_s / 60),
    agent_max_turns: String(s.limits.agent_max_turns),
    check_timeout_min: trim2(s.limits.check_timeout_s / 60),
    run_max_cost_usd: String(s.limits.run_max_cost_usd),
    run_max_duration_h: trim2(s.limits.run_max_duration_s / 3600),
  }
}

export function isDirty(form: SettingsForm, base: SettingsForm): boolean {
  return (Object.keys(form) as (keyof SettingsForm)[]).some((k) => {
    if (k === 'custom_model' && form.model_choice !== CUSTOM_MODEL && base.model_choice !== CUSTOM_MODEL) return false
    return form[k].trim() !== base[k].trim()
  })
}

const num = (v: string) => (v.trim() === '' ? NaN : Number(v))
const isInt = (n: number) => Number.isInteger(n)

// mirror server/src/mifal/schemas.py RuntimeSettings patterns
const BRANCH_RE = /^[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}$/
const MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9._:[\]/-]{0,99}$/

export function validate(form: SettingsForm): FormErrors {
  const e: FormErrors = {}
  const repo = form.repo.trim()
  if (repo && !REPO_RE.test(repo)) e.repo = 'Use the form owner/name, for example acme/website.'
  const branch = form.base_branch.trim()
  if (/\s/.test(branch)) e.base_branch = 'A branch name cannot contain spaces.'
  else if (branch && !BRANCH_RE.test(branch)) e.base_branch = 'Use letters, digits, “.”, “_”, “-” and “/”; it cannot start with “-” or “.”.'

  const intField = (k: keyof typeof BOUNDS & keyof SettingsForm, label: string, unit = '') => {
    const n = num(form[k])
    const { min, max } = BOUNDS[k]
    if (!Number.isFinite(n) || !isInt(n)) e[k] = `Enter a whole number${unit}.`
    else if (n < min || n > max) e[k] = `${label} must be between ${min} and ${max}${unit}.`
  }
  intField('poll_interval_s', 'Poll interval', ' seconds')
  intField('max_concurrent', 'Concurrent runs')
  intField('agent_max_turns', 'Max turns')

  if (form.model_choice === CUSTOM_MODEL && !form.custom_model.trim()) e.custom_model = 'Enter a model id.'
  else if (/\s/.test(form.custom_model.trim())) e.custom_model = 'A model id cannot contain spaces.'
  else if (form.model_choice === CUSTOM_MODEL && !MODEL_RE.test(form.custom_model.trim())) e.custom_model = 'Use letters, digits and . _ : - / [ ] (for example claude-sonnet-5-5).'

  const scaled = (formKey: keyof SettingsForm, boundKey: keyof typeof BOUNDS, factor: number, range: string) => {
    const n = num(form[formKey])
    const { min, max } = BOUNDS[boundKey]
    if (!Number.isFinite(n)) e[formKey] = 'Enter a number.'
    else {
      const s = Math.round(n * factor)
      if (s < min || s > max) e[formKey] = range
    }
  }
  scaled('agent_timeout_min', 'agent_timeout_s', 60, 'Between 30 seconds (0.5) and 24 hours (1440).')
  scaled('check_timeout_min', 'check_timeout_s', 60, 'Between 5 seconds (0.1) and 24 hours (1440).')
  scaled('run_max_duration_h', 'run_max_duration_s', 3600, 'Between 1 minute (0.02) and 7 days (168).')

  const cost = num(form.run_max_cost_usd)
  if (!Number.isFinite(cost)) e.run_max_cost_usd = 'Enter an amount in dollars.'
  else if (cost <= 0 || cost > BOUNDS.run_max_cost_usd.max) e.run_max_cost_usd = 'Between $0.01 and $1000.'
  return e
}

/**
 * Form -> API payload. Fields the user did not touch keep their original API value, so
 * unit conversion (seconds <-> minutes/hours) never drifts what is stored.
 */
export function toSettings(form: SettingsForm, base: RuntimeSettings): RuntimeSettings {
  const initial = toForm(base)
  const same = (k: keyof SettingsForm) => form[k].trim() === initial[k].trim()
  return {
    repo: form.repo.trim() || null,
    base_branch: form.base_branch.trim() || null,
    poll_interval_s: Number(form.poll_interval_s),
    max_concurrent: Number(form.max_concurrent),
    default_model: form.model_choice === CUSTOM_MODEL ? form.custom_model.trim() : form.model_choice,
    default_effort: base.default_effort,
    tip_effort: base.tip_effort,
    limits: {
      agent_timeout_s: same('agent_timeout_min') ? base.limits.agent_timeout_s : Math.round(Number(form.agent_timeout_min) * 60),
      agent_max_turns: Number(form.agent_max_turns),
      check_timeout_s: same('check_timeout_min') ? base.limits.check_timeout_s : Math.round(Number(form.check_timeout_min) * 60),
      run_max_cost_usd: Number(form.run_max_cost_usd),
      run_max_duration_s: same('run_max_duration_h') ? base.limits.run_max_duration_s : Math.round(Number(form.run_max_duration_h) * 3600),
    },
  }
}
