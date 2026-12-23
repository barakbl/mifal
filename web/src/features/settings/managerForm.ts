// The board manager's part of the settings forms (docs/manager.md). Everything lives in the flat form values, under
// `mgr_*` keys: a repo's empty string (or INHERIT for a level) means "inherit", a global level of INHERIT means "the
// action's default".
import type { ManagerDefaults, ManagerEffort, ManagerLevel, ManagerOverrides } from '@/lib/api/types'
import { EXAMPLE_MODEL_ID } from '@/lib/models'

export const INHERIT = '__inherit'
export const LEVELS: readonly ManagerLevel[] = ['off', 'suggest', 'auto']
const MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9._:[\]/-]{0,99}$/

type Values = Record<string, string>
export type ManagerScope = 'global' | 'repo'

export interface ManagerNum {
  key: 'daily_cap_usd' | 'sweep_interval_s' | 'stuck_factor' | 'max_auto_per_cause'
  label: string
  unit: string
  min: number
  max: number
  int: boolean
  help: string
}

export const MANAGER_NUMS: Record<ManagerNum['key'], ManagerNum> = {
  daily_cap_usd: { key: 'daily_cap_usd', label: 'Daily cap', unit: 'USD', min: 0, max: 100000, int: false, help: 'What the manager’s agent may spend per day and repo. Above it the manager asks no more; 0 turns the agent off.' },
  sweep_interval_s: { key: 'sweep_interval_s', label: 'Sweep interval', unit: 'seconds', min: 30, max: 3600, int: true, help: 'How often the board is checked for problems. A change on the board wakes it sooner.' },
  stuck_factor: { key: 'stuck_factor', label: 'Stuck factor', unit: '×', min: 1, max: 20, int: true, help: 'A step is stuck when it runs this many times longer than usual (and for at least 20 minutes).' },
  max_auto_per_cause: { key: 'max_auto_per_cause', label: 'Automatic actions per problem', unit: 'actions', min: 0, max: 10, int: true, help: 'How many times the manager acts by itself on one cause; the next decision is a suggestion.' },
}
const NUM_KEYS = Object.keys(MANAGER_NUMS) as ManagerNum['key'][]

export const levelKey = (action: string) => `mgr_level_${action}`
const triFrom = (v: boolean | null | undefined) => (v == null ? INHERIT : v ? 'on' : 'off')
const triTo = (s: string | undefined): boolean | null => (s === 'on' ? true : s === 'off' ? false : null)

/** The `mgr_*` entries of a form for the global defaults or a repo's overrides. */
export function toManagerForm(m: ManagerDefaults | ManagerOverrides | undefined, scope: ManagerScope): Values {
  const out: Values = {}
  const num = (k: ManagerNum['key']) => (m?.[k] == null ? '' : String(m[k]))
  if (scope === 'global') {
    const g = m as ManagerDefaults | undefined
    out.mgr_enabled = g?.enabled ? 'on' : 'off'
    out.mgr_paused = g?.paused ? 'on' : 'off'
    out.mgr_digest = g?.digest ? 'on' : 'off'
    out.mgr_model = g?.model ?? ''
    out.mgr_escalation_model = g?.escalation_model ?? ''
    out.mgr_effort = g?.effort ?? 'medium'
    out.mgr_escalation_effort = g?.escalation_effort ?? 'medium'
    out.mgr_review_model = g?.review_model ?? ''
    out.mgr_review_effort = g?.review_effort ?? 'high'
  } else {
    out.mgr_enabled = triFrom(m?.enabled)
    out.mgr_paused = triFrom(m?.paused)
    out.mgr_digest = triFrom(m?.digest)
    out.mgr_model = m?.model ?? ''
    out.mgr_escalation_model = m?.escalation_model ?? ''
    out.mgr_effort = m?.effort ?? ''
    out.mgr_escalation_effort = m?.escalation_effort ?? ''
    out.mgr_review_model = m?.review_model ?? ''
    out.mgr_review_effort = m?.review_effort ?? ''
  }
  for (const k of NUM_KEYS) out[`mgr_${k}`] = num(k)
  for (const [name, level] of Object.entries(m?.levels ?? {})) out[levelKey(name)] = level
  return out
}

export function validateManager(v: Values, scope: ManagerScope): Record<string, string | undefined> {
  const e: Record<string, string | undefined> = {}
  const blankOk = scope === 'repo'
  for (const k of NUM_KEYS) {
    const spec = MANAGER_NUMS[k]
    const t = (v[`mgr_${k}`] ?? '').trim()
    if (t === '') { if (!blankOk) e[`mgr_${k}`] = 'Enter a number.'; continue }
    const n = Number(t)
    if (!Number.isFinite(n)) e[`mgr_${k}`] = 'Enter a number.'
    else if (spec.int && !Number.isInteger(n)) e[`mgr_${k}`] = 'Enter a whole number.'
    else if (n < spec.min || n > spec.max) e[`mgr_${k}`] = `Between ${spec.min} and ${spec.max} ${spec.unit}.`
  }
  for (const k of ['mgr_model', 'mgr_escalation_model', 'mgr_review_model']) {
    const t = (v[k] ?? '').trim()
    if (t === '') { if (!blankOk) e[k] = 'Enter a model id.' }
    else if (!MODEL_RE.test(t)) e[k] = `Use letters, digits and . _ : - / [ ] (for example ${EXAMPLE_MODEL_ID}).`
  }
  return e
}

/** The levels the user listed (everything that is not INHERIT or blank). */
function levelsOf(v: Values): Record<string, ManagerLevel> {
  const out: Record<string, ManagerLevel> = {}
  for (const [k, val] of Object.entries(v)) {
    if (k.startsWith('mgr_level_') && (LEVELS as readonly string[]).includes(val)) out[k.slice('mgr_level_'.length)] = val as ManagerLevel
  }
  return out
}

const numOf = (v: Values, k: ManagerNum['key']): number | null => {
  const t = (v[`mgr_${k}`] ?? '').trim()
  return t === '' ? null : Number(t)
}

export const EFFORTS = ['low', 'medium', 'high'] as const
const effortOf = (t: string | undefined): ManagerEffort | null => ((EFFORTS as readonly string[]).includes(t ?? '') ? (t as ManagerEffort) : null)

export function managerFromGlobalForm(v: Values, base: ManagerDefaults): ManagerDefaults {
  return {
    ...base, // keeps what the form has no field for (report_misses)
    enabled: v.mgr_enabled === 'on',
    paused: v.mgr_paused === 'on',
    digest: v.mgr_digest === 'on',
    model: (v.mgr_model ?? '').trim() || base.model,
    escalation_model: (v.mgr_escalation_model ?? '').trim() || base.escalation_model,
    effort: effortOf(v.mgr_effort) ?? base.effort,
    escalation_effort: effortOf(v.mgr_escalation_effort) ?? base.escalation_effort,
    review_model: (v.mgr_review_model ?? '').trim() || base.review_model,
    review_effort: effortOf(v.mgr_review_effort) ?? base.review_effort,
    daily_cap_usd: numOf(v, 'daily_cap_usd') ?? base.daily_cap_usd,
    sweep_interval_s: numOf(v, 'sweep_interval_s') ?? base.sweep_interval_s,
    stuck_factor: numOf(v, 'stuck_factor') ?? base.stuck_factor,
    max_auto_per_cause: numOf(v, 'max_auto_per_cause') ?? base.max_auto_per_cause,
    levels: levelsOf(v),
  }
}

export function managerFromRepoForm(v: Values): ManagerOverrides {
  return {
    enabled: triTo(v.mgr_enabled),
    paused: triTo(v.mgr_paused),
    digest: triTo(v.mgr_digest),
    model: (v.mgr_model ?? '').trim() || null,
    escalation_model: (v.mgr_escalation_model ?? '').trim() || null,
    effort: effortOf(v.mgr_effort),
    escalation_effort: effortOf(v.mgr_escalation_effort),
    review_model: (v.mgr_review_model ?? '').trim() || null,
    review_effort: effortOf(v.mgr_review_effort),
    daily_cap_usd: numOf(v, 'daily_cap_usd'),
    sweep_interval_s: numOf(v, 'sweep_interval_s'),
    stuck_factor: numOf(v, 'stuck_factor'),
    max_auto_per_cause: numOf(v, 'max_auto_per_cause'),
    levels: levelsOf(v),
  }
}

/** The risky actions (`risky` in the catalog) whose effective level in the form is `auto`. */
export function riskyAutoOf(
  v: Values, catalog: readonly { name: string; risky: boolean }[], inherited: Record<string, ManagerLevel> = {},
): string[] {
  return catalog
    .filter((a) => a.risky && ((v[levelKey(a.name)] ?? INHERIT) === INHERIT ? inherited[a.name] : v[levelKey(a.name)]) === 'auto')
    .map((a) => a.name)
}
