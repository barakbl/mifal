// The rules of the "New experiment" wizard (#1423): steps, checks, summaries, request bodies, a draft read back into the form and the
// text kept while the owner is away. Pure: Wizard.tsx only renders. The limits are those of server/src/mifal/lab.py (limits.json).
import { friendlyModel, OPUS, SONNET } from '@/lib/models'
import type { LabBlocks, LabExperimentDetail } from '@/lib/api/types'
import { effortName } from './lib'
import limits from './limits.json'

export const TICKETS_MIN = limits.tickets_min
export const TICKETS_MAX = limits.tickets_max
export const BUDGET_MAX = limits.budget_max_usd
export const LOOKS: readonly number[] = limits.looks

export const H0_TEXT = 'Both sides name the right files equally often. Any difference is chance.'
export const NOTHING_KNOWN = 'Nothing known yet.'
export const TICKETS_HINT = `From ${TICKETS_MIN} to ${TICKETS_MAX}. More tickets give a surer answer.`
export const BUDGET_HINT = `At most $${BUDGET_MAX}. mifal stops before it goes over this.`
export const TICKETS_ERROR = `Enter a whole number from ${TICKETS_MIN} to ${TICKETS_MAX}.`
export const BUDGET_ERROR = `Enter an amount above $0 and at most $${BUDGET_MAX}.`

export interface Option { value: string; label: string }
/** What the sides step offers, read from the catalog of blocks (#1460): the changes the form can write, and the values of each. */
export interface Choices {
  /** the kinds of difference between A and B, in the order the form shows them */
  fields: { value: WizardForm['field']; title: string }[]
  models: Option[]
  efforts: Option[]
}

/** The changes of the catalog this form can write, as its `field` says. A new kind of change needs the form to know it (docs/lab.md "Blocks"). */
const WRITABLE: { id: string; field: WizardForm['field'] }[] = [{ id: 'planner_effort', field: 'effort' }, { id: 'planner_model', field: 'model' }]

export function choicesOf(blocks: LabBlocks): Choices {
  const by = new Map(blocks.changes.map((c) => [c.id, c]))
  const values = (id: string): Option[] => (by.get(id)?.values ?? []).map((v) => ({ value: v.value, label: v.label }))
  return {
    fields: WRITABLE.flatMap((w) => { const c = by.get(w.id); return c ? [{ value: w.field, title: c.name }] : [] }),
    models: values('planner_model'),
    efforts: values('planner_effort'),
  }
}
const lower = (s: string) => (s ? s[0].toLowerCase() + s.slice(1) : s)

export type StepId = 'kind' | 'sides' | 'expect' | 'size'
export const TITLES: Record<StepId, string> = { kind: 'Question', sides: 'Two sides', expect: 'What you expect', size: 'Size and limit' }

export interface WizardForm {
  kind: 'planner' | 'self_check'
  question: string
  background: string
  /** what differs between A and B */
  field: 'effort' | 'model'
  /** the model on both sides (field effort, and the self-check) */
  model: string
  /** the effort on both sides (field model, and the self-check) */
  effort: string
  /** side A and side B: an effort when `field` is effort, else a model id */
  a: string
  b: string
  h1: string
  h0: string
  min_difference: string
  tickets: string
  budget_usd: string
  /** the step the owner is on, and the furthest one reached */
  at: number
  max: number
}

export function blank(): WizardForm {
  return {
    kind: 'planner', question: '', background: '', field: 'effort', model: OPUS, effort: 'medium', a: 'medium', b: 'high',
    h1: '', h0: H0_TEXT, min_difference: '5', tickets: '', budget_usd: '', at: 0, max: 0,
  }
}

/** The sides when the owner picks what differs: effort medium against high, or Sonnet against Opus. */
export function sidesFor(field: WizardForm['field']): Pick<WizardForm, 'a' | 'b'> {
  return field === 'model' ? { a: SONNET, b: OPUS } : { a: 'medium', b: 'high' }
}

export const stepsOf = (f: WizardForm): StepId[] => (f.kind === 'self_check' ? ['kind', 'sides', 'size'] : ['kind', 'sides', 'expect', 'size'])

const isWhole = (s: string) => /^\d+$/.test(s.trim())
const isAmount = (s: string) => /^\d+(\.\d+)?$/.test(s.trim())

/** What is wrong on one step, by field name; empty when it is fine. */
export function check(step: StepId, f: WizardForm): Record<string, string> {
  const x: Record<string, string> = {}
  const self = f.kind === 'self_check'
  if (step === 'kind' && !self) {
    const q = f.question.trim()
    if (!q) x.question = 'Write the question in one sentence.'
    else if (!q.endsWith('?')) x.question = 'End the question with a question mark.'
  }
  if (step === 'sides' && !self && f.a === f.b) x.b = 'A and B are the same, so there is nothing to compare. Choose another setting for one of them.'
  if (step === 'expect') {
    if (!f.h1.trim()) x.h1 = 'Write what you expect to see.'
    if (!f.h0.trim()) x.h0 = 'Write what you would see if the change does nothing.'
    const p = f.min_difference.trim()
    if (!isAmount(p) || Number(p) < 1 || Number(p) > 50) x.min_difference = 'Enter a number from 1 to 50.'
  }
  if (step === 'size') {
    const n = Number(f.tickets.trim())
    if (!isWhole(f.tickets) || n < TICKETS_MIN || n > TICKETS_MAX) x.tickets = TICKETS_ERROR
    const m = Number(f.budget_usd.trim())
    if (!isAmount(f.budget_usd) || !(m > 0) || m > BUDGET_MAX) x.budget_usd = BUDGET_ERROR
  }
  return x
}

/** The first step with something wrong, with its errors; null when the form can be saved. */
export function firstBad(f: WizardForm): { step: number; errors: Record<string, string> } | null {
  const all = stepsOf(f)
  for (let i = 0; i < all.length; i++) {
    const errors = check(all[i], f)
    if (Object.keys(errors).length) return { step: i, errors }
  }
  return null
}

/** The one line a finished step folds to. */
export function summary(step: StepId, f: WizardForm): string {
  if (step === 'kind') return f.kind === 'self_check' ? 'Self-check: does the Lab find no difference when both sides are the same?' : f.question.trim()
  if (step === 'sides') {
    if (f.kind === 'self_check') return `${friendlyModel(f.model)}, ${lower(effortName(f.effort))}, on both sides`
    const of = (v: string) => (f.field === 'model' ? friendlyModel(v) : effortName(v))
    return `A ${lower(of(f.a))}, B ${lower(of(f.b))}. Both with ${f.field === 'model' ? lower(effortName(f.effort)) : friendlyModel(f.model)}`
  }
  if (step === 'expect') return `${f.h1.trim()} At least ${f.min_difference.trim()} points.`
  return `${f.tickets.trim()} tickets, up to $${f.budget_usd.trim()}.`
}

type Side = { model: string; effort: string }
const sideOf = (f: WizardForm, which: 'a' | 'b'): Side => (f.field === 'model' ? { model: f[which], effort: f.effort } : { model: f.model, effort: f[which] })

export type DraftBody = Record<string, unknown>

/**
 * The body of the request. A new Planner draft carries the whole plan; an edit sends the fields the form shows, and `looks` only
 * when the tickets changed and `main_measure` only when the draft has none, so what was written elsewhere stays.
 */
export function toBody(f: WizardForm, draft?: LabExperimentDetail | null, replicates: number | null = null): DraftBody {
  const tickets = Number(f.tickets.trim())
  const budget_usd = Number(f.budget_usd.trim())
  if (replicates !== null) return { replicates, budget_usd } // a repeat that is saved as a replication (#1422): the plan is its original's
  if (draft && draft.replicates !== null) return { budget_usd } // a replication keeps the plan of its original
  if (f.kind === 'self_check') {
    const own = { model: f.model, effort: f.effort, tickets, budget_usd }
    return draft ? own : { template: 'same-against-same', ...own }
  }
  const body: DraftBody = {
    mode: 'trial',
    question: f.question.trim(),
    background: f.background.trim() || NOTHING_KNOWN,
    h1: f.h1.trim(),
    h0: f.h0.trim(),
    change: { field: f.field === 'model' ? 'planner_model' : 'planner_effort', a: sideOf(f, 'a'), b: sideOf(f, 'b') },
    min_difference: Number((Number(f.min_difference.trim()) / 100).toFixed(4)),
    tickets,
    budget_usd,
  }
  const looks = LOOKS.filter((x) => x <= tickets)
  if (!draft) return { ...body, main_measure: 'file_match', side_measures: ['cost_usd'], looks }
  if (draft.tickets !== tickets) body.looks = looks
  if (!draft.main_measure) body.main_measure = 'file_match'
  return body
}

const text = (v: string | number | null | undefined) => (v === null || v === undefined ? '' : String(v))

/** Which step lacks a field the server named as missing. */
const STEP_OF_FIELD: Record<string, StepId> = { question: 'kind', background: 'kind', change: 'sides', h1: 'expect', h0: 'expect', tickets: 'size', budget_usd: 'size' }

/**
 * A draft as the form shows it, opened at the first step with a gap (else the last); null when the form cannot show it without losing
 * something: an Explore, a change of model and effort together, a change whose sides are unknown, or settings that differ where the
 * form has one for both sides. A replication is read as far as it goes: only its budget can change. `bare` skips the sides, for a
 * repeat that asks only the budget and never shows them.
 */
export function fromDraft(d: LabExperimentDetail, ended = false, bare = false): WizardForm | null {
  if (d.mode !== 'trial') return null
  const f = blank()
  const self = !!d.self_check
  // a replication draft is read as far as it goes; an ended one (a source to repeat, #1422) has its sides resolved and is read in full
  const replication = d.replicates !== null && !ended
  f.kind = self ? 'self_check' : 'planner'
  f.tickets = text(d.tickets)
  f.budget_usd = text(d.budget_usd)
  if (self) {
    if (d.sides?.a.model) f.model = d.sides.a.model
    if (d.sides?.a.effort) f.effort = d.sides.a.effort
  } else {
    f.question = d.question
    f.background = d.background
    f.h1 = d.h1
    f.h0 = d.h0 || H0_TEXT
    f.min_difference = d.min_difference === null ? '5' : text(Number((d.min_difference * 100).toFixed(2)))
    if (d.change) {
      const field = d.change.field
      const s = d.sides
      // bare: the sides are not mapped (a repeat that asks only the budget never shows them, #1422)
      if (!replication && !bare) {
        if ((field !== 'planner_effort' && field !== 'planner_model') || !s || !s.a.model || !s.b.model || !s.a.effort || !s.b.effort) return null
        if (field === 'planner_effort') {
          if (s.a.model !== s.b.model) return null
          Object.assign(f, { field: 'effort', model: s.a.model, a: s.a.effort, b: s.b.effort })
        } else {
          if (s.a.effort !== s.b.effort) return null
          Object.assign(f, { field: 'model', effort: s.a.effort, a: s.a.model, b: s.b.model })
        }
      }
    }
  }
  const all = stepsOf(f)
  const lacking = new Set(d.missing.map((m) => STEP_OF_FIELD[m]).filter(Boolean))
  const gap = all.findIndex((s) => lacking.has(s) || Object.keys(check(s, f)).length > 0)
  f.at = gap < 0 ? all.length - 1 : gap
  f.max = f.at
  return f
}

// -- Repeat on other tickets (#1422) ----------------------------------------------------------------------------------------------

/** What "Repeat on other tickets" opens: the form prefilled from an ended experiment. */
export interface Repeat {
  /** the experiment that is repeated */
  id: number
  /** set: the draft is saved as a replication of this experiment and only the budget is asked; null: it is saved as a new draft */
  replicates: number | null
  form: WizardForm
  /** the plan cannot be shown in the form (a change of model and effort together): only the budget step is shown, no summaries of the plan */
  bare: boolean
  /** the line under the title, `id="repeat-note"` */
  note: string
}

/**
 * The form for repeating an ended experiment, or null when it needs the whole plan in the form and the form cannot show it (an
 * Explore; a stopped Trial or a self-check whose change is model and effort together). A counted or decided Trial, and any replication
 * (it repeats its original), become a replication: the server fixes its plan, so only the budget is asked and a plan the form cannot
 * show (model and effort together) is simply not shown (`bare`). The server refuses to replicate a stopped Trial and a self-check, so
 * those fill the normal wizard and become a new draft; a stopped Trial names the old one in its background.
 */
export function repeatOf(d: LabExperimentDetail): Repeat | null {
  const self = !!d.self_check
  const replicates = self ? null : d.replicates ?? (d.state === 'stopped' ? null : d.id)
  let form = fromDraft(d, true)
  let bare = false
  if (!form && replicates !== null && d.mode === 'trial') {
    form = fromDraft(d, true, true)
    bare = form !== null
  }
  if (!form) return null
  form.at = form.max = stepsOf(form).length - 1 // the last step: only the size and the limit are left to answer
  if (!self && d.replicates === null && d.state === 'stopped') {
    const base = form.background.trim() === NOTHING_KNOWN ? '' : form.background.trim()
    const reason = d.stop_reason.trim()
    form.background = [base, `Repeats experiment ${d.id}, which was stopped${reason ? `: ${reason}` : ''}`].filter(Boolean).join('\n\n')
  }
  const pick = replicates !== null ? 'The Lab picks tickets that were not used there.' : 'The Lab picks the least-used tickets first.'
  return { id: d.id, replicates, form, bare, note: `The plan is filled in from experiment ${d.id}. ${pick}` }
}

// -- the text kept while the owner is away --------------------------------------------------------------------------------------

const memory = new Map<string, string>()
export const keptKey = (repo: string, edit: number | null, repeat: number | null = null) =>
  `mifal.lab.form.${repo}.${repeat !== null ? `repeat.${repeat}` : edit === null ? 'new' : `edit.${edit}`}`

const STRINGS = ['question', 'background', 'model', 'effort', 'a', 'b', 'h1', 'h0', 'min_difference', 'tickets', 'budget_usd'] as const
function isForm(v: unknown): v is WizardForm {
  if (typeof v !== 'object' || v === null) return false
  const o = v as Record<string, unknown>
  return (
    (o.kind === 'planner' || o.kind === 'self_check') && (o.field === 'effort' || o.field === 'model') &&
    STRINGS.every((k) => typeof o[k] === 'string') &&
    Number.isInteger(o.at) && Number.isInteger(o.max) && (o.at as number) >= 0 && (o.max as number) >= (o.at as number) && (o.max as number) < 4
  )
}

/** The kept form, or null when there is none or the value is damaged. */
export function readKept(key: string): WizardForm | null {
  let raw: string | null = memory.get(key) ?? null
  try {
    raw = window.sessionStorage.getItem(key) ?? raw
  } catch {
    // storage is closed (a private window): the copy in memory stands
  }
  if (raw === null) return null
  try {
    const v: unknown = JSON.parse(raw)
    return isForm(v) ? v : null
  } catch {
    return null
  }
}

export function writeKept(key: string, f: WizardForm): void {
  const raw = JSON.stringify(f)
  memory.set(key, raw)
  try {
    window.sessionStorage.setItem(key, raw)
  } catch {
    // storage is closed or full: it is kept in memory for this tab's page
  }
}

export function dropKept(key: string): void {
  memory.delete(key)
  try {
    window.sessionStorage.removeItem(key)
  } catch {
    // storage is closed: nothing was kept there
  }
}
