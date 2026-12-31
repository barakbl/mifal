// Form models for the global defaults and the per-repo overrides (docs/multirepo.md §3).
// Values are the strings the inputs hold; for overrides an empty string means "inherit" (null).
import { EFFORTS, type Effort, type GlobalSettings, type PublishSettings, type RepoSettings, type RuntimeLimits, type RuntimeLimitsOverride, type PlannerBoost, type TipEffort, type TipModel, type WebAccessSettings } from '@/lib/api/types'
import { challengerFromForm, toChallengerForm, validateChallenger } from './challengerForm'
import { managerFromGlobalForm, managerFromRepoForm, toManagerForm, validateManager } from './managerForm'
import { CUSTOM_MODEL, MODEL_PRESETS, REPO_RE } from './model'
import { EXAMPLE_MODEL_ID } from '@/lib/models'

export type NumKey =
  | 'poll_interval_s' | 'max_concurrent_total' | 'max_concurrent_checks' | 'max_concurrent' | 'worktree_keep_days' | 'idle_poll_interval_s' | 'phone_audit_max_routes' | 'phone_audit_timeout_s'
  | 'agent_timeout_s' | 'agent_max_turns' | 'baseline_timeout_min' | 'check_timeout_s' | 'run_max_cost_usd' | 'run_max_duration_s' | 'agent_extensions'

export interface NumSpec {
  key: NumKey
  label: string
  help: string
  unit: string
  /** UI value = raw / factor */
  factor: number
  /** raw units */
  min: number
  max: number
  int: boolean
  testId: string
}

export const SPECS: Record<NumKey, NumSpec> = {
  poll_interval_s: { key: 'poll_interval_s', label: 'Poll interval', unit: 'seconds', factor: 1, min: 5, max: 3600, int: true, testId: 'poll', help: 'How often GitHub is checked for new and changed issues.' },
  max_concurrent_total: { key: 'max_concurrent_total', label: 'Max concurrent runs (all repos)', unit: 'runs', factor: 1, min: 1, max: 50, int: true, testId: 'max-total', help: 'Runs in progress at once across every repo. Repos share this cap fairly.' },
  max_concurrent_checks: { key: 'max_concurrent_checks', label: 'Max concurrent checks (all repos)', unit: 'checks', factor: 1, min: 1, max: 20, int: true, testId: 'max-checks', help: 'Check scripts such as test suites and builds that run at once on this machine. Others wait for a free slot.' },
  max_concurrent: { key: 'max_concurrent', label: 'Max concurrent runs', unit: 'runs', factor: 1, min: 1, max: 10, int: true, testId: 'max-concurrent', help: 'Runs at once in this repo, within the global cap.' },
  worktree_keep_days: { key: 'worktree_keep_days', label: 'Keep idle worktrees', unit: 'days', factor: 1, min: 0, max: 365, int: true, testId: 'worktree-keep-days', help: 'How long the worktree of a finished run is kept before the cleanup removes it. The branch is kept, so a retry makes the worktree again.' },
  phone_audit_max_routes: { key: 'phone_audit_max_routes', label: 'Phone shots: routes per run', unit: 'routes', factor: 1, min: 0, max: 50, int: true, testId: 'phone-max-routes', help: 'How many pages a run takes before and after phone shots of for the UI and UX reviewers. The rest are named in their brief. 0 turns the shots off.' },
  phone_audit_timeout_s: { key: 'phone_audit_timeout_s', label: 'Phone shots: time limit', unit: 'seconds', factor: 1, min: 30, max: 3600, int: true, testId: 'phone-timeout', help: 'The longest each of the before and after shots may take (the web app is built once for each). Pages not shot by then are named in the brief.' },
  idle_poll_interval_s: { key: 'idle_poll_interval_s', label: 'Idle poll interval', unit: 'seconds', factor: 1, min: 5, max: 3600, int: true, testId: 'idle-poll', help: 'How often an idle repo is checked. A mifal:ready label added on GitHub is seen up to this long later on an idle repo. The same value as the poll interval turns it off.' },
  baseline_timeout_min: { key: 'baseline_timeout_min', label: 'Baseline timeout', unit: 'minutes', factor: 1, min: 1, max: 600, int: true, testId: 'baseline-timeout', help: 'How long the failed tests are run on the base commit to tell old failures from new ones. When it runs out the baseline is stopped and the failures count as the branch’s.' },
  agent_timeout_s: { key: 'agent_timeout_s', label: 'Agent step timeout', unit: 'minutes', factor: 60, min: 30, max: 86400, int: true, testId: 'agent-timeout', help: 'The longest a single agent step may take before it is stopped.' },
  agent_extensions: { key: 'agent_extensions', label: 'Automatic extensions', unit: 'times', factor: 1, min: 0, max: 2, int: true, testId: 'agent-extensions', help: 'How often mifal gives an agent step that makes progress more time by itself before it asks you. 0 turns it off: a step stops at its time limit and waits for you.' },
  agent_max_turns: { key: 'agent_max_turns', label: 'Agent max turns', unit: 'turns', factor: 1, min: 1, max: 1000, int: true, testId: 'agent-turns', help: 'Conversation turns an agent may take in one step.' },
  check_timeout_s: { key: 'check_timeout_s', label: 'Check timeout', unit: 'minutes', factor: 60, min: 5, max: 86400, int: true, testId: 'check-timeout', help: 'The longest a check script may run. A timeout counts as a failed check.' },
  run_max_cost_usd: { key: 'run_max_cost_usd', label: 'Run cost cap', unit: 'USD', factor: 1, min: 0.01, max: 1000, int: false, testId: 'cost-cap', help: 'A run fails once agents have spent this much.' },
  run_max_duration_s: { key: 'run_max_duration_s', label: 'Run max duration', unit: 'hours', factor: 3600, min: 60, max: 7 * 86400, int: true, testId: 'max-duration', help: 'Wall-clock limit for a whole run, from start to PR.' },
}

/** The weekday of the weekly follow-up cleanup ticket (`follow_up_cleanup_day`). */
export const WEEKDAYS = [
  { value: 'mon', label: 'Monday' }, { value: 'tue', label: 'Tuesday' }, { value: 'wed', label: 'Wednesday' },
  { value: 'thu', label: 'Thursday' }, { value: 'fri', label: 'Friday' }, { value: 'sat', label: 'Saturday' },
  { value: 'sun', label: 'Sunday' },
] as const

export const LIMIT_KEYS = ['agent_timeout_s', 'agent_extensions', 'agent_max_turns', 'check_timeout_s', 'run_max_cost_usd', 'run_max_duration_s'] as const satisfies readonly (keyof RuntimeLimits)[]

/** The Chat switches: what to push to Telegram (key of `ChatSettings`, label). All on by default. */
export const CHAT_NOTIFY = [
  ['notify_question', 'Questions'],
  ['notify_environment', 'Environment problems'],
  ['notify_run_failed', 'Failed runs'],
  ['notify_merge_failed', 'Failed merges'],
  ['notify_needs_review', 'PRs that need review'],
  ['notify_base_red', 'Red main'],
  ['notify_usage_limit', 'Claude usage limit'],
] as const

export type FormValues = Record<string, string>
export type FormErrors = Record<string, string | undefined>

export const INHERIT = '__inherit'
export const MAX_ENV_ALLOW = 50
const ENV_NAME_RE = /^[A-Za-z_][A-Za-z0-9_]{0,127}$/

/** env_allow lives in the form as one comma-joined string (names never contain commas). */
export const envToForm = (names: string[] | undefined): string => (names ?? []).join(',')
/** #709: the web access hosts live in the form as one text (commas, spaces or lines between hosts). */
export const WEB_HOST_RE = /^(?:\*\.)?[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*$/i
export const webDomainsFromForm = (s: string | undefined): string[] => [...new Set((s ?? '').split(/[\s,]+/).map((x) => x.trim().toLowerCase()).filter(Boolean))]
export const envFromForm = (s: string | undefined): string[] => (s ?? '').split(',').map((x) => x.trim()).filter(Boolean)
/** learn_from_runs: tri-state per repo (INHERIT | 'on' | 'off'), 'on' | 'off' globally. */
export const learnToForm = (v: boolean | null | undefined): string => (v == null ? INHERIT : v ? 'on' : 'off')
export const learnFromForm = (s: string | undefined): boolean | null => (s === 'on' ? true : s === 'off' ? false : null)
export const DEFAULT_REPO_CONCURRENCY = 1

const trim2 = (n: number) => String(Number(n.toFixed(2)))
export const toDisplay = (spec: NumSpec, raw: number) => trim2(raw / spec.factor)
const fmtBound = (spec: NumSpec, raw: number) => trim2(raw / spec.factor)

/** Error for a numeric field, or undefined. Blank is allowed when `blankOk` (override = inherit). */
export function numError(spec: NumSpec, s: string, blankOk: boolean): string | undefined {
  const t = s.trim()
  if (t === '') return blankOk ? undefined : 'Enter a number.'
  const n = Number(t)
  if (!Number.isFinite(n)) return 'Enter a number.'
  if (spec.int && spec.factor === 1 && !Number.isInteger(n)) return 'Enter a whole number.'
  const raw = spec.int ? Math.round(n * spec.factor) : n * spec.factor
  if (raw < spec.min || raw > spec.max) return `Between ${fmtBound(spec, spec.min)} and ${fmtBound(spec, spec.max)} ${spec.unit}.`
  return undefined
}

/** API value for a field; an untouched field keeps its original raw value (no unit-conversion drift). */
export function numValue(spec: NumSpec, s: string, original: number | null | undefined): number | null {
  const t = s.trim()
  if (t === '') return null
  if (original != null && t === toDisplay(spec, original)) return original
  const raw = Number(t) * spec.factor
  return spec.int ? Math.round(raw) : raw
}

const MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9._:[\]/-]{0,99}$/
const BRANCH_RE = /^[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}$/

export function modelToForm(model: string | null): { model_choice: string; custom_model: string } {
  if (model == null || model === '') return { model_choice: INHERIT, custom_model: '' }
  return MODEL_PRESETS.some((m) => m.value === model)
    ? { model_choice: model, custom_model: '' }
    : { model_choice: CUSTOM_MODEL, custom_model: model }
}
export function modelFromForm(v: FormValues): string | null {
  if (v.model_choice === INHERIT) return null
  return v.model_choice === CUSTOM_MODEL ? v.custom_model.trim() : v.model_choice
}
function modelError(v: FormValues): string | undefined {
  if (v.model_choice !== CUSTOM_MODEL) return undefined
  const m = v.custom_model.trim()
  if (!m) return 'Enter a model id.'
  if (!MODEL_RE.test(m)) return `Use letters, digits and . _ : - / [ ] (for example ${EXAMPLE_MODEL_ID}).`
  return undefined
}

/** Effort: INHERIT = null (global: "Model default"; per repo: inherit the global value). */
export const effortToForm = (e: Effort | null): string => e ?? INHERIT
export const tipEffortFromForm = (s: string | undefined): TipEffort | null => (s === 'off' || s === 'on' || s === 'compare' ? s : null)
export const tipModelFromForm = (s: string | undefined): TipModel | null => (s === 'off' || s === 'on' || s === 'compare' ? s : null)
export const plannerBoostFromForm = (s: string | undefined): PlannerBoost | null => (s === 'off' || s === 'on' || s === 'compare' ? s : null)
export const effortFromForm = (v: FormValues): Effort | null => (EFFORTS as string[]).includes(v.effort_choice) ? (v.effort_choice as Effort) : null

export function isDirty(a: FormValues, b: FormValues): boolean {
  return Object.keys({ ...a, ...b }).some((k) => {
    if (k === 'custom_model' && a.model_choice !== CUSTOM_MODEL && b.model_choice !== CUSTOM_MODEL) return false
    return (a[k] ?? '').trim() !== (b[k] ?? '').trim()
  })
}

/* ---- global defaults ---- */

export function toGlobalForm(g: GlobalSettings): FormValues {
  const v: FormValues = {
    poll_interval_s: String(g.poll_interval_s),
    max_concurrent_total: String(g.max_concurrent_total),
    max_concurrent_checks: String(g.max_concurrent_checks),
    baseline_timeout_min: String(g.baseline_timeout_min ?? 20),
    host: g.host,
    port: String(g.port),
    ...modelToForm(g.default_model),
    effort_choice: effortToForm(g.default_effort),
    tip_effort: g.tip_effort ?? 'off',
    tip_model: g.tip_model ?? 'off',
    planner_boost: g.planner_boost ?? 'off',
    learn_from_runs: g.learn_from_runs === false ? 'off' : 'on',
    self_update: g.self_update ?? 'notify',
    telegram_enabled: g.chat?.telegram_enabled ? 'on' : 'off',
    ...Object.fromEntries(CHAT_NOTIFY.map(([k]) => [k, g.chat?.[k] === false ? 'off' : 'on'])),
    merge_manager: g.merge_manager ? 'on' : 'off',
    pause_deploys: g.pause_deploys ? 'on' : 'off',
    node_name: g.node_name ?? '',
    auto_take_authors: (g.auto_take_authors ?? []).join(', '),
    lab_pdf_dir: g.lab?.pdf_dir ?? '',
    ...toManagerForm(g.manager, 'global'),
    ...toChallengerForm(g.challenger),
  }
  for (const k of LIMIT_KEYS) v[k] = toDisplay(SPECS[k], g.limits[k])
  return v
}

export function validateGlobal(v: FormValues): FormErrors {
  const e: FormErrors = {}
  for (const k of ['poll_interval_s', 'max_concurrent_total', 'max_concurrent_checks', 'baseline_timeout_min', ...LIMIT_KEYS] as const) e[k] = numError(SPECS[k], v[k], false)
  if (v.model_choice === INHERIT) e.custom_model = 'Pick a model.'
  else e.custom_model = modelError(v)
  const host = v.host.trim()
  if (!host || /\s/.test(host)) e.host = 'Enter a host such as 127.0.0.1.'
  const port = Number(v.port.trim())
  if (v.port.trim() === '' || !Number.isInteger(port) || port < 1 || port > 65535) e.port = 'A port between 1 and 65535.'
  if (!/^([a-z0-9][a-z0-9._-]{0,62})?$/.test(v.node_name.trim())) e.node_name = 'Lowercase letters, digits, dots, dashes and underscores, such as barakbl-laptop.'
  Object.assign(e, validateManager(v, 'global'))
  Object.assign(e, validateChallenger(v))
  return Object.fromEntries(Object.entries(e).filter(([, x]) => x))
}

export function fromGlobalForm(v: FormValues, base: GlobalSettings): GlobalSettings {
  const limits = { ...base.limits }
  for (const k of LIMIT_KEYS) limits[k] = numValue(SPECS[k], v[k], base.limits[k]) ?? base.limits[k]
  return {
    poll_interval_s: Number(v.poll_interval_s),
    max_concurrent_total: Number(v.max_concurrent_total),
    max_concurrent_checks: Number(v.max_concurrent_checks),
    baseline_timeout_min: Number(v.baseline_timeout_min),
    default_model: modelFromForm(v) ?? base.default_model,
    default_effort: effortFromForm(v),
    tip_effort: tipEffortFromForm(v.tip_effort) ?? 'off',
    tip_model: tipModelFromForm(v.tip_model) ?? 'off',
    planner_boost: plannerBoostFromForm(v.planner_boost) ?? 'off',
    limits,
    learn_from_runs: v.learn_from_runs !== 'off',
    host: v.host.trim(),
    port: Number(v.port),
    self_update: (['off', 'notify', 'auto'] as const).find((m) => m === v.self_update) ?? base.self_update,
    self_update_interval_s: base.self_update_interval_s,
    chat: {
      ...base.chat, telegram_enabled: v.telegram_enabled === 'on',
      ...Object.fromEntries(CHAT_NOTIFY.map(([k]) => [k, v[k] !== 'off'])),
    },
    merge_manager: v.merge_manager === 'on',
    tldr_style: base.tldr_style,
    pause_deploys: v.pause_deploys === 'on',
    node_name: v.node_name.trim(),
    auto_take_authors: v.auto_take_authors.split(/[\s,]+/).filter(Boolean),
    manager: managerFromGlobalForm(v, base.manager),
    challenger: challengerFromForm(v, base.challenger),
    lab: { hours: base.lab?.hours ?? '', pdf_dir: v.lab_pdf_dir.trim() }, // the hours have no field on the page: a nested block is saved whole, so the hours are copied
  }
}

/* ---- per-repo overrides ---- */

export function toRepoForm(o: RepoSettings): FormValues {
  const v: FormValues = {
    repo: o.repo ?? '',
    base_branch: o.base_branch ?? '',
    max_concurrent: o.max_concurrent == null ? '' : String(o.max_concurrent),
    worktree_keep_days: o.worktree_keep_days == null ? '' : String(o.worktree_keep_days),
    idle_poll_interval_s: o.idle_poll_interval_s == null ? '' : String(o.idle_poll_interval_s),
    phone_audit_max_routes: o.phone_audit_max_routes == null ? '' : String(o.phone_audit_max_routes),
    phone_audit_timeout_s: o.phone_audit_timeout_s == null ? '' : String(o.phone_audit_timeout_s),
    default_workflow: o.default_workflow ?? INHERIT,
    ...modelToForm(o.default_model),
    effort_choice: effortToForm(o.default_effort),
    tip_effort: o.tip_effort ?? INHERIT,
    tip_model: o.tip_model ?? INHERIT,
    planner_boost: o.planner_boost ?? INHERIT,
    learn_from_runs: learnToForm(o.learn_from_runs),
    stack_umbrellas: learnToForm(o.stack_umbrellas),
    reuse_agent_tests: learnToForm(o.reuse_agent_tests),
    answer_first: learnToForm(o.answer_first),
    follow_up_cleanup: learnToForm(o.follow_up_cleanup),
    follow_up_cleanup_day: o.follow_up_cleanup_day ?? INHERIT,
    labels_locked: learnToForm(o.labels_locked),
    local_tests: o.local_tests ?? INHERIT,
    agent_wall: o.agent_wall ?? INHERIT,
    merge_tests: o.merge_tests ?? INHERIT,
    tests_in: o.tests_in ?? INHERIT,
    brain_approval: o.brain_approval ?? INHERIT,
    env_allow: envToForm(o.env_allow),
    publish_mode: o.publish?.mode ?? 'site',
    publish_dir: o.publish?.dir ?? 'public',
    publish_base_url: o.publish?.base_url ?? '',
    web_domains: (o.web_access?.domains ?? []).join(', '),
    web_planner: (o.web_access?.roles ?? ['planner', 'coder']).includes('planner') ? 'on' : 'off',
    web_coder: (o.web_access?.roles ?? ['planner', 'coder']).includes('coder') ? 'on' : 'off',
    web_ask: o.web_access?.ask === false ? 'off' : 'on',
    web_builtin: o.web_access?.builtin === false ? 'off' : 'on',
    web_hold: String(o.web_access?.hold_minutes ?? 10),
    ...toManagerForm(o.manager, 'repo'),
  }
  for (const k of LIMIT_KEYS) v[k] = o.limits[k] == null ? '' : toDisplay(SPECS[k], o.limits[k])
  return v
}

export function validateRepo(v: FormValues): FormErrors {
  const e: FormErrors = {}
  const repo = v.repo.trim()
  if (repo && !REPO_RE.test(repo)) e.repo = 'Use the form owner/name, for example acme/website.'
  const b = v.base_branch.trim()
  if (/\s/.test(b)) e.base_branch = 'A branch name cannot contain spaces.'
  else if (b && !BRANCH_RE.test(b)) e.base_branch = 'Use letters, digits, “.”, “_”, “-” and “/”; it cannot start with “-” or “.”.'
  for (const k of ['max_concurrent', 'worktree_keep_days', 'idle_poll_interval_s', 'phone_audit_max_routes', 'phone_audit_timeout_s', ...LIMIT_KEYS] as const) e[k] = numError(SPECS[k], v[k], true)
  e.custom_model = modelError(v)
  Object.assign(e, validateManager(v, 'repo'))
  const names = envFromForm(v.env_allow)
  if (names.length > MAX_ENV_ALLOW) e.env_allow = `At most ${MAX_ENV_ALLOW} variables.`
  else if (names.some((n) => !ENV_NAME_RE.test(n))) e.env_allow = 'A variable name uses letters, digits and underscores.'
  const dir = (v.publish_dir ?? 'public').trim()
  if (!PUBLISH_DIR_RE.test(dir) || dir.split('/').some((x) => x === '.' || x === '..')) e.publish_dir = 'A folder in the repo, such as public or docs/site: letters, digits, “.”, “_”, “-” and “/”, no “..”.'
  const url = (v.publish_base_url ?? '').trim()
  if (url && !/^https?:\/\/\S+$/.test(url)) e.publish_base_url = 'Start with http:// or https://, for example https://acme.github.io/website/.'
  const hosts = webDomainsFromForm(v.web_domains)
  const bad = hosts.find((h) => !WEB_HOST_RE.test(h))
  if (bad) e.web_domains = `“${bad}” is not a host. Use names such as example.org or *.example.org.`
  else if (hosts.length > 50) e.web_domains = 'At most 50 hosts.'
  const hold = Number(v.web_hold ?? '10')
  if (v.web_hold !== undefined && !(Number.isInteger(hold) && hold >= 1 && hold <= 120)) e.web_hold = 'Use a whole number of minutes from 1 to 120.'
  return Object.fromEntries(Object.entries(e).filter(([, x]) => x))
}

export function fromRepoForm(v: FormValues, base: RepoSettings): RepoSettings {
  const limits = {} as RuntimeLimitsOverride
  for (const k of LIMIT_KEYS) limits[k] = numValue(SPECS[k], v[k], base.limits[k])
  return {
    repo: v.repo.trim() || null,
    base_branch: v.base_branch.trim() || null,
    max_concurrent: numValue(SPECS.max_concurrent, v.max_concurrent, base.max_concurrent),
    default_model: modelFromForm(v),
    default_effort: effortFromForm(v),
    tip_effort: tipEffortFromForm(v.tip_effort),
    tip_model: tipModelFromForm(v.tip_model),
    planner_boost: plannerBoostFromForm(v.planner_boost),
    limits,
    default_workflow: v.default_workflow && v.default_workflow !== INHERIT ? v.default_workflow : null,
    env_allow: envFromForm(v.env_allow),
    learn_from_runs: learnFromForm(v.learn_from_runs),
    stack_umbrellas: learnFromForm(v.stack_umbrellas),
    reuse_agent_tests: learnFromForm(v.reuse_agent_tests),
    answer_first: learnFromForm(v.answer_first),
    follow_up_cleanup: learnFromForm(v.follow_up_cleanup),
    follow_up_cleanup_day: WEEKDAYS.find((d) => d.value === v.follow_up_cleanup_day)?.value ?? null,
    labels_locked: learnFromForm(v.labels_locked),
    local_tests: v.local_tests === 'everything' || v.local_tests === 'near_change' ? v.local_tests : null,
    agent_wall: v.agent_wall === 'off' || v.agent_wall === 'report' || v.agent_wall === 'on' ? v.agent_wall : null,
    merge_tests: v.merge_tests === 'local' || v.merge_tests === 'ci' ? v.merge_tests : null,
    tests_in: v.tests_in === 'local' || v.tests_in === 'ci' ? v.tests_in : null,
    brain_approval: v.brain_approval === 'everything' || v.brain_approval === 'decisions' || v.brain_approval === 'auto' ? v.brain_approval : null,
    worktree_keep_days: numValue(SPECS.worktree_keep_days, v.worktree_keep_days, base.worktree_keep_days),
    idle_poll_interval_s: numValue(SPECS.idle_poll_interval_s, v.idle_poll_interval_s, base.idle_poll_interval_s),
    phone_audit_max_routes: numValue(SPECS.phone_audit_max_routes, v.phone_audit_max_routes, base.phone_audit_max_routes),
    phone_audit_timeout_s: numValue(SPECS.phone_audit_timeout_s, v.phone_audit_timeout_s, base.phone_audit_timeout_s),
    publish: publishFromForm(v),
    ...(base.shared_files?.length ? { shared_files: base.shared_files } : {}), // set in config.yaml; the form keeps it
    ...(base.test_map_global_files?.length ? { test_map_global_files: base.test_map_global_files } : {}), // same
    manager: {
      ...managerFromRepoForm(v),
      ...(base.manager?.report_misses == null ? {} : { report_misses: base.manager.report_misses }), // set in config.yaml; the form keeps it
    },
    ...(v.web_domains === undefined ? {} : { web_access: webAccessFromForm(v, base) }), // a form without the row leaves it alone
  }
}

const PUBLISH_DIR_RE = /^[A-Za-z0-9._-]+(\/[A-Za-z0-9._-]+)*$/

/** The publish section, always sent: a missing field keeps its stored value, so the defaults must be said (the server drops them from config.yaml). */
function publishFromForm(v: FormValues): PublishSettings {
  const mode = v.publish_mode === 'download' ? 'download' : 'site'
  const dir = (v.publish_dir ?? 'public').trim() || 'public'
  const base_url = (v.publish_base_url ?? '').trim() || null
  return { mode, dir, base_url }
}

function webAccessFromForm(v: FormValues, base: RepoSettings): WebAccessSettings {
  const roles: WebAccessSettings['roles'] = []
  if (v.web_planner !== 'off') roles.push('planner')
  if (v.web_coder !== 'off') roles.push('coder')
  return {
    domains: webDomainsFromForm(v.web_domains), roles, ask: v.web_ask !== 'off', hold_minutes: Number(v.web_hold ?? '10') || 10,
    builtin: v.web_builtin !== 'off', added: base.web_access?.added ?? [], // who allowed which host is kept
  }
}
