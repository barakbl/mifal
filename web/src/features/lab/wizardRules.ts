// The rules of the "New experiment" wizard (#1423): steps, checks, summaries, request bodies, a draft read back into the form and the
// text kept while the owner is away. Pure: Wizard.tsx only renders. The limits are those of server/src/mifal/lab.py (limits.json).
import { friendlyModel, OPUS, SONNET } from '@/lib/models'
import type { LabBlocks, LabExperimentDetail, LabSides, LabWhyKey } from '@/lib/api/types'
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
/** A number the Trial stores for each side (#1461): the parts of "one number divided by another". `lower` is better when it is true. */
export interface NumberOption extends Option { lower: boolean }
/** What the sides step offers, read from the catalog of blocks (#1460): the changes the form can write, and the values of each. */
export interface Choices {
  /** the kinds of difference between A and B, in the order the form shows them */
  fields: { value: WizardForm['field']; title: string }[]
  models: Option[]
  efforts: Option[]
  /** what can be counted as the main measure (#1461), file match first */
  measures: Option[]
  /** the numbers a measure can divide by another */
  numbers: NumberOption[]
}

/** The changes of the catalog this form can write, as its `field` says. A new kind of change needs the form to know it (docs/lab.md "Blocks"). */
const WRITABLE: { id: string; field: WizardForm['field'] }[] = [
  { id: 'planner_effort', field: 'effort' }, { id: 'planner_model', field: 'model' }, { id: 'planner_brain_notes', field: 'brain' },
  { id: 'planner_instructions', field: 'instructions' }, { id: 'planner_turns', field: 'turns' },
]
const FIELD_ID: Record<WizardForm['field'], string> = {
  effort: 'planner_effort', model: 'planner_model', brain: 'planner_brain_notes', instructions: 'planner_instructions', turns: 'planner_turns',
}

export function choicesOf(blocks: LabBlocks): Choices {
  const by = new Map(blocks.changes.map((c) => [c.id, c]))
  const values = (id: string): Option[] => (by.get(id)?.values ?? []).map((v) => ({ value: v.value, label: v.label }))
  return {
    fields: WRITABLE.flatMap((w) => { const c = by.get(w.id); return c ? [{ value: w.field, title: c.name }] : [] }),
    models: values('planner_model'),
    efforts: values('planner_effort'),
    measures: blocks.measures.filter((m) => m.id !== 'right_files').map((m) => ({ value: m.id, label: m.name })), // right_files is the older name of file match
    numbers: (blocks.numbers ?? []).map((n) => ({ value: n.id, label: n.name, lower: n.direction === 'lower' })),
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
  field: 'effort' | 'model' | 'brain' | 'instructions' | 'turns'
  /** the model on both sides (field effort, and the self-check) */
  model: string
  /** the effort on both sides (field model, and the self-check) */
  effort: string
  /** side A and side B: an effort when `field` is effort, a model id for model, `on` or `off` for the brain notes, `today`, `commit` or
   *  `file` for the instructions, a number of turns for the turn limit */
  a: string
  b: string
  /** the commit, the text and the file name of a side whose instructions are a commit or a file (#1461) */
  a_commit: string
  b_commit: string
  a_text: string
  b_text: string
  a_name: string
  b_name: string
  /** the main measure: a measure id, or `ratio` for `top` divided by `bottom` (#1461) */
  measure: string
  top: string
  bottom: string
  h1: string
  h0: string
  min_difference: string
  tickets: string
  budget_usd: string
  /** the step the owner is on, and the furthest one reached */
  at: number
  max: number
  /** #1462: the reasons mifal gave for the parts it filled in from a question; a reason goes when its field is edited. Never sent. */
  why?: Partial<Record<LabWhyKey, string>>
}

/** The step each reason is shown on, and the fields whose edit removes it. */
export const WHY_STEP: Record<LabWhyKey, StepId> = { blocks: 'sides', h1: 'expect', h0: 'expect', min_difference: 'expect', tickets: 'size', budget: 'size' }
const WHY_OF_FIELD: Partial<Record<keyof WizardForm, LabWhyKey>> = {
  field: 'blocks', model: 'blocks', effort: 'blocks', a: 'blocks', b: 'blocks', h1: 'h1', h0: 'h0', min_difference: 'min_difference', tickets: 'tickets', budget_usd: 'budget',
}

/** `patch` is an edit by the owner: the reasons of the fields it touches go. */
export function withoutWhy(f: WizardForm, patch: Partial<WizardForm>): Partial<WizardForm> {
  if (!f.why) return patch
  const gone = new Set(Object.keys(patch).map((k) => WHY_OF_FIELD[k as keyof WizardForm]).filter(Boolean))
  if (gone.size === 0) return patch
  return { ...patch, why: Object.fromEntries(Object.entries(f.why).filter(([k]) => !gone.has(k as LabWhyKey))) }
}

/** The reasons that are still there for one step, in the order of the form. */
export function whyOf(f: WizardForm, step: StepId): { key: LabWhyKey; text: string }[] {
  return (Object.keys(WHY_STEP) as LabWhyKey[]).filter((k) => WHY_STEP[k] === step && f.why?.[k]).map((k) => ({ key: k, text: f.why![k]! }))
}

export function blank(): WizardForm {
  return {
    kind: 'planner', question: '', background: '', field: 'effort', model: OPUS, effort: 'medium', a: 'medium', b: 'high',
    a_commit: '', b_commit: '', a_text: '', b_text: '', a_name: '', b_name: '', measure: 'file_match', top: 'cost_usd', bottom: 'hits',
    h1: '', h0: H0_TEXT, min_difference: '5', tickets: '', budget_usd: '', at: 0, max: 0,
  }
}

// -- the main measure (#1461) ---------------------------------------------------------------------------------------------------

/** The measures that are a fraction between 0 and 1: the form asks for points and sends a fraction. */
const isFraction = (f: Pick<WizardForm, 'measure'>) => f.measure === 'file_match'
export const RATIO = 'ratio'
/** The id the plan carries: the measure, or `cost_usd/hits`. */
export const measureId = (f: Pick<WizardForm, 'measure' | 'top' | 'bottom'>) => (f.measure === RATIO ? `${f.top}/${f.bottom}` : f.measure)

const UNITS: Record<string, string> = { cost_usd: 'dollars', minutes: 'minutes', turns: 'turns' }
const H0_BY_MEASURE: Record<string, string> = {
  file_match: H0_TEXT,
  cost_usd: 'Both sides cost the same for a plan. Any difference is chance.',
  minutes: 'Both sides take the same time for a plan. Any difference is chance.',
  turns: 'Both sides take the same number of turns for a plan. Any difference is chance.',
  [RATIO]: 'Both sides come out the same on this measure. Any difference is chance.',
}
const MIN_BY_MEASURE: Record<string, string> = { file_match: '5', cost_usd: '0.1', minutes: '1', turns: '2', [RATIO]: '0.1' }

/** The unit the "smallest difference" is asked in: points of file match, or the unit of the measure. */
export function minUnit(f: WizardForm): string {
  return isFraction(f) ? 'points' : f.measure === RATIO ? `${UNITS[f.top] ?? f.top} per ${f.bottom === 'hits' ? 'right file' : f.bottom.replace(/_/g, ' ')}` : (UNITS[f.measure] ?? f.measure)
}

/** A change of the main measure: the text of "what if the change does nothing" and the smallest difference follow it while they are still the default. */
export function withMeasure(f: WizardForm, patch: Partial<Pick<WizardForm, 'measure' | 'top' | 'bottom'>>): Partial<WizardForm> {
  const next = { ...f, ...patch }
  const out: Partial<WizardForm> = { ...patch }
  if (Object.values(H0_BY_MEASURE).includes(f.h0.trim())) out.h0 = H0_BY_MEASURE[next.measure] ?? H0_TEXT
  if (f.min_difference.trim() === (MIN_BY_MEASURE[f.measure] ?? '')) out.min_difference = MIN_BY_MEASURE[next.measure] ?? ''
  return out
}

/** What a repeat of a stopped Trial keeps of the plan beyond the form (#1572). The looks are computed again only when the tickets changed. */
function carried(f: WizardForm, from: RepeatFrom, tickets: number, looks: number[]): DraftBody {
  const id = measureId(f)
  const same = from.main_measure === id || (f.measure === 'file_match' && from.main_measure === 'right_files')
  const kept = from.side_measures.filter((x) => x !== id)
  const own = same ? from.side_measures : kept
  return {
    ...(from.source ? { source: from.source } : {}),
    ...(from.other_explanations ? { other_explanations: from.other_explanations } : {}),
    main_measure: id,
    // The default only when taking out the new main measure emptied a list that had something: an empty list stays empty.
    side_measures: own.length > 0 || from.side_measures.length === 0 ? own : sideMeasuresFor(id),
    looks: from.tickets === tickets && from.looks.length > 0 ? from.looks : looks,
  }
}

/** The side measures of a plan: never the main measure (a side measure explains and never decides). */
const sideMeasuresFor = (id: string) => (id === 'cost_usd' ? ['file_match'] : ['cost_usd'])

/** The sides when the owner picks what differs: effort medium against high, or Sonnet against Opus. */
export function sidesFor(field: WizardForm['field']): Pick<WizardForm, 'a' | 'b'> {
  switch (field) {
    case 'model': return { a: SONNET, b: OPUS }
    case 'brain': return { a: 'on', b: 'off' }
    case 'instructions': return { a: 'today', b: 'commit' }
    case 'turns': return { a: '20', b: '40' }
    default: return { a: 'medium', b: 'high' }
  }
}

const SHA = /^[0-9a-f]{7,40}$/i
const MAX_TEXT = 32 * 1024
const TURNS_MAX = 500

/** What is wrong with one side of the instructions; '' when it is fine. */
function instructionsError(f: WizardForm, which: 'a' | 'b'): string {
  const source = f[which]
  if (source === 'commit' && !SHA.test(f[`${which}_commit`].trim())) return 'Enter a commit: 7 to 40 letters and digits.'
  if (source === 'file' && !f[`${which}_text`].trim()) return 'Choose a file with the instructions.'
  if (source === 'file' && new TextEncoder().encode(f[`${which}_text`]).length > MAX_TEXT) return `The file is longer than ${MAX_TEXT / 1024} KB.`
  return ''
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
  if (step === 'sides' && !self && f.field === 'turns') {
    for (const w of ['a', 'b'] as const) {
      const n = Number(f[w].trim())
      if (!isWhole(f[w]) || n < 1 || n > TURNS_MAX) x[w] = `Enter a whole number from 1 to ${TURNS_MAX}.`
    }
  }
  if (step === 'sides' && !self && f.field === 'instructions') {
    for (const w of ['a', 'b'] as const) {
      const why = instructionsError(f, w)
      if (why) x[f[w] === 'commit' ? `${w}_commit` : `${w}_file`] = why
    }
  }
  if (step === 'sides' && !self && Object.keys(x).length === 0) {
    const same = f.field === 'instructions'
      ? f.a === f.b && (f.a === 'today' || (f.a === 'commit' ? f.a_commit.trim().toLowerCase() === f.b_commit.trim().toLowerCase() : f.a_text === f.b_text))
      : f.field === 'turns' ? Number(f.a) === Number(f.b) : f.a === f.b
    if (same) x.b = 'A and B are the same, so there is nothing to compare. Choose another setting for one of them.'
  }
  if (step === 'expect') {
    if (!f.h1.trim()) x.h1 = 'Write what you expect to see.'
    if (!f.h0.trim()) x.h0 = 'Write what you would see if the change does nothing.'
    const p = f.min_difference.trim()
    if (isFraction(f)) {
      if (!isAmount(p) || Number(p) < 1 || Number(p) > 50) x.min_difference = 'Enter a number from 1 to 50.'
    } else if (!isAmount(p) || !(Number(p) > 0)) x.min_difference = 'Enter an amount above 0.'
    if (f.measure === RATIO) {
      if (f.top === f.bottom) x.bottom = 'Choose two different numbers.'
    }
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
    if (f.field === 'brain') return 'A with the brain notes, B without them. Both with the same prompt otherwise'
    if (f.field === 'turns') return `A at most ${f.a.trim()} turns, B at most ${f.b.trim()} turns`
    if (f.field === 'instructions') return `A ${instructionsName(f, 'a')}, B ${instructionsName(f, 'b')}`
    const of = (v: string) => (f.field === 'model' ? friendlyModel(v) : effortName(v))
    return `A ${lower(of(f.a))}, B ${lower(of(f.b))}. Both with ${f.field === 'model' ? lower(effortName(f.effort)) : friendlyModel(f.model)}`
  }
  if (step === 'expect') return `${f.h1.trim()} At least ${f.min_difference.trim()} ${minUnit(f)}.`
  return `${f.tickets.trim()} tickets, up to $${f.budget_usd.trim()}.`
}

/** "today's instructions", "the instructions of commit abc1234", "the instructions in v2.md". */
function instructionsName(f: WizardForm, which: 'a' | 'b'): string {
  const source = f[which]
  if (source === 'commit') return `the instructions of commit ${f[`${which}_commit`].trim().slice(0, 7)}`
  if (source === 'file') return `the instructions in ${f[`${which}_name`] || 'a file'}`
  return "today's instructions"
}

/** One side of the instructions as the request writes it: `today`, `commit:<sha>`, or the text read in the browser. */
function instructionsSide(f: WizardForm, which: 'a' | 'b'): string | { text: string; name: string } {
  const source = f[which]
  if (source === 'commit') return `commit:${f[`${which}_commit`].trim().toLowerCase()}`
  if (source === 'file') return { text: f[`${which}_text`], name: f[`${which}_name`] || 'instructions.md' }
  return 'today'
}

function changeOf(f: WizardForm): { field: string; a: unknown; b: unknown } {
  const field = FIELD_ID[f.field]
  switch (f.field) {
    case 'brain': return { field, a: true, b: false }
    case 'turns': return { field, a: Number(f.a.trim()), b: Number(f.b.trim()) }
    case 'instructions': return { field, a: instructionsSide(f, 'a'), b: instructionsSide(f, 'b') }
    default: return { field, a: sideOf(f, 'a'), b: sideOf(f, 'b') }
  }
}

type Side = { model: string; effort: string }
const sideOf = (f: WizardForm, which: 'a' | 'b'): Side => (f.field === 'model' ? { model: f[which], effort: f.effort } : { model: f.model, effort: f[which] })

export type DraftBody = Record<string, unknown>

/**
 * The body of the request. A new Planner draft carries the whole plan; an edit sends the fields the form shows, and `looks` only
 * when the tickets changed and `main_measure` only when the draft has none, so what was written elsewhere stays. `from` (a repeat of a
 * stopped Trial, #1572) brings what the form does not show: `source`, `other_explanations`, and `looks` and `side_measures` as they were.
 */
export function toBody(f: WizardForm, draft?: LabExperimentDetail | null, replicates: number | null = null, from: RepeatFrom | null = null): DraftBody {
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
    change: changeOf(f),
    min_difference: isFraction(f) ? Number((Number(f.min_difference.trim()) / 100).toFixed(4)) : Number(f.min_difference.trim()),
    tickets,
    budget_usd,
  }
  const looks = LOOKS.filter((x) => x <= tickets)
  if (!draft && from) return { ...body, ...carried(f, from, tickets, looks) }
  if (!draft) return { ...body, main_measure: measureId(f), side_measures: sideMeasuresFor(measureId(f)), looks }
  if (draft.tickets !== tickets) body.looks = looks
  // the main measure is sent only when it differs from the draft's (file match and its older name right_files are one); then the side
  // measures the draft has stay, except the main measure itself
  const same = draft.main_measure === measureId(f) || (f.measure === 'file_match' && draft.main_measure === 'right_files')
  if (!same) {
    body.main_measure = measureId(f)
    const kept = (draft.side_measures ?? []).filter((x) => x !== measureId(f))
    body.side_measures = kept.length > 0 ? kept : sideMeasuresFor(measureId(f))
  }
  return body
}

const text = (v: string | number | null | undefined) => (v === null || v === undefined ? '' : String(v))

/** Which step lacks a field the server named as missing. */
const STEP_OF_FIELD: Record<string, StepId> = { question: 'kind', background: 'kind', change: 'sides', h1: 'expect', h0: 'expect', tickets: 'size', budget_usd: 'size' }

/** The main measure of a draft into the form: a measure id, or `top/bottom`. False when the form cannot show it. */
function readMeasure(f: WizardForm, id: string): boolean {
  if (!id || id === 'file_match' || id === 'right_files') return true
  if (id in UNITS) { f.measure = id; return true }
  const [top, bottom, ...more] = id.split('/')
  if (!top || !bottom || more.length > 0) return false
  Object.assign(f, { measure: RATIO, top, bottom })
  return true
}

/** A change this form writes beyond the model and the effort, read back from the plan (the sides hold the text and the numbers). */
function readNewChange(f: WizardForm, c: NonNullable<LabExperimentDetail['change']>): boolean {
  if (c.field === 'planner_brain_notes') {
    if (c.a !== true || c.b !== false) return false // the form writes A with the notes and B without
    Object.assign(f, { field: 'brain', a: 'on', b: 'off' })
    return true
  }
  if (c.field === 'planner_turns') {
    if (typeof c.a !== 'number' || typeof c.b !== 'number') return false
    Object.assign(f, { field: 'turns', a: String(c.a), b: String(c.b) })
    return true
  }
  if (c.field === 'planner_instructions') {
    const out: Partial<WizardForm> = { field: 'instructions' }
    for (const w of ['a', 'b'] as const) {
      const side = c[w]
      if (typeof side !== 'object' || side === null) return false
      const o = side as { source?: unknown; ref?: unknown; text?: unknown }
      if (o.source === 'today') out[w] = 'today'
      else if (o.source === 'commit' && typeof o.ref === 'string') Object.assign(out, { [w]: 'commit', [`${w}_commit`]: o.ref })
      else if (o.source === 'file' && typeof o.text === 'string') Object.assign(out, { [w]: 'file', [`${w}_text`]: o.text, [`${w}_name`]: typeof o.ref === 'string' ? o.ref : '' })
      else return false
    }
    Object.assign(f, out)
    return true
  }
  return false
}

/**
 * A draft as the form shows it, opened at the first step with a gap (else the last); null when the form cannot show it without losing
 * something: an Explore, a change of model and effort together, a change whose sides are unknown, or settings that differ where the
 * form has one for both sides. A replication is read as far as it goes: only its budget can change. `bare` skips the sides, for a
 * repeat that asks only the budget and never shows them.
 */
export type PlanLike = Pick<LabExperimentDetail, 'mode' | 'replicates' | 'self_check' | 'tickets' | 'budget_usd' | 'question' | 'background' | 'h1' | 'h0' | 'main_measure' | 'min_difference' | 'change' | 'sides' | 'missing'>

export function fromDraft(d: PlanLike, ended = false, bare = false): WizardForm | null {
  if (d.mode !== 'trial') return null
  if ((d as { own?: unknown }).own) return null // a bring-your-own test (#1465) is written from a file: the form cannot show it, and keeps the CLI command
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
    if (!readMeasure(f, d.main_measure)) return null
    f.min_difference = d.min_difference === null ? (MIN_BY_MEASURE[f.measure] ?? '5') : text(isFraction(f) ? Number((d.min_difference * 100).toFixed(2)) : d.min_difference)
    if (d.change) {
      const field = d.change.field
      const s = d.sides
      // bare: the sides are not mapped (a repeat that asks only the budget never shows them, #1422)
      if (!replication && !bare) {
        if (field === 'planner_effort' || field === 'planner_model') {
          if (!s || !s.a.model || !s.b.model || !s.a.effort || !s.b.effort) return null
          if (field === 'planner_effort') {
            if (s.a.model !== s.b.model) return null
            Object.assign(f, { field: 'effort', model: s.a.model, a: s.a.effort, b: s.b.effort })
          } else {
            if (s.a.effort !== s.b.effort) return null
            Object.assign(f, { field: 'model', effort: s.a.effort, a: s.a.model, b: s.b.model })
          }
        } else if (!readNewChange(f, d.change)) return null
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

// -- A plan drafted from a question (#1462) ------------------------------------------------------------------------------------

/**
 * The form for the plan mifal drafted from a question, opened on its last step with the reasons. Null when the form cannot hold the plan
 * without changing it: model and effort together, a measure the form does not know, sides that differ in more than the change, or a value
 * the form refuses (`firstBad`). `fromDraft` decides what the form can read. Such a plan is shown as facts and saved as it is.
 */
export function formOfAnswer(plan: Record<string, unknown>, sides: LabSides | null, why: Partial<Record<LabWhyKey, string>>): WizardForm | null {
  const change = plan.change as LabExperimentDetail['change']
  if (!change) return null
  const like = {
    mode: 'trial', replicates: null, self_check: '', main_measure: String(plan.main_measure), missing: [], sides, change,
    tickets: plan.tickets as number | null, budget_usd: plan.budget_usd as number | null, question: String(plan.question ?? ''), background: String(plan.background ?? ''),
    h1: String(plan.h1 ?? ''), h0: String(plan.h0 ?? ''), min_difference: (plan.min_difference as number | null | undefined) ?? null,
  } satisfies PlanLike
  const f = fromDraft(like)
  if (!f || firstBad(f)) return null
  const last = stepsOf(f).length - 1
  return { ...f, at: last, max: last, why }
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
  /** a repeat that is saved as a new draft carries what the form does not show (#1572); null for a replication and a self-check */
  from: RepeatFrom | null
}

/** The parts of the plan of a stopped Trial that the form has no field for (#1572), and what its `looks` were made for. */
export interface RepeatFrom {
  source: string
  other_explanations: string
  looks: number[]
  side_measures: string[]
  main_measure: string
  tickets: number | null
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
  const from: RepeatFrom | null = replicates === null && !self
    ? { source: d.source ?? '', other_explanations: d.other_explanations ?? '', looks: d.looks ?? [], side_measures: d.side_measures ?? [], main_measure: d.main_measure, tickets: d.tickets }
    : null
  return { id: d.id, replicates, form, bare, note: `The plan is filled in from experiment ${d.id}. ${pick}`, from }
}

// -- the text kept while the owner is away --------------------------------------------------------------------------------------

const memory = new Map<string, string>()
export const keptKey = (repo: string, edit: number | null, repeat: number | null = null) =>
  `mifal.lab.form.${repo}.${repeat !== null ? `repeat.${repeat}` : edit === null ? 'new' : `edit.${edit}`}`

const STRINGS = ['question', 'background', 'model', 'effort', 'a', 'b', 'h1', 'h0', 'min_difference', 'tickets', 'budget_usd'] as const
const FIELDS = ['effort', 'model', 'brain', 'instructions', 'turns']
const EXTRA = ['a_commit', 'b_commit', 'a_text', 'b_text', 'a_name', 'b_name', 'measure', 'top', 'bottom'] as const
function isForm(v: unknown): v is WizardForm {
  if (typeof v !== 'object' || v === null) return false
  const o = v as Record<string, unknown>
  return (
    (o.kind === 'planner' || o.kind === 'self_check') && typeof o.field === 'string' && FIELDS.includes(o.field) &&
    STRINGS.every((k) => typeof o[k] === 'string') && EXTRA.every((k) => o[k] === undefined || typeof o[k] === 'string') &&
    Number.isInteger(o.at) && Number.isInteger(o.max) && (o.at as number) >= 0 && (o.max as number) >= (o.at as number) && (o.max as number) < 4
  )
}

function rawKept(key: string): string | null {
  let raw: string | null = memory.get(key) ?? null
  try {
    raw = window.sessionStorage.getItem(key) ?? raw
  } catch {
    // storage is closed (a private window): the copy in memory stands
  }
  return raw
}

function parseKept(key: string): Record<string, unknown> | null {
  const raw = rawKept(key)
  if (raw === null) return null
  try {
    const v: unknown = JSON.parse(raw)
    return typeof v === 'object' && v !== null ? (v as Record<string, unknown>) : null
  } catch {
    return null
  }
}

/** The kept form, or null when there is none or the value is damaged. */
export function readKept(key: string): WizardForm | null {
  const v = parseKept(key)
  if (!isForm(v)) return null
  const { draft_updated: _basis, ...form } = v as WizardForm & { draft_updated?: unknown }
  return { ...blank(), ...form } // a form kept before the new fields has none of them
}

/** The `updated` time of the draft the kept form was typed on (#1572); null for a form kept without one (an old copy, or no draft). */
export function keptBasis(key: string): string | null {
  const v = parseKept(key)
  return v && typeof v.draft_updated === 'string' ? v.draft_updated : null
}

/** Keep the form; `basis` is the `updated` time of the draft it was typed on, so a draft that changed elsewhere is not overwritten by it. */
export function writeKept(key: string, f: WizardForm, basis: string | null = null): void {
  const raw = JSON.stringify(basis === null ? f : { ...f, draft_updated: basis })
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

// -- the question in plain words that was asked last (#1462) -------------------------------------------------------------------------
// The question's id is in the address (`?ask=ID`), and "New experiment" in the list links without it, so the tab keeps the last id for a repo:
// leaving the page and coming back finds the running (or paid) answer again.
const askMemory = new Map<string, string>()
export const askKey = (repo: string): string => `mifal.lab.ask.${repo}`

/** The id of the last question asked in this repo in this tab, or null. */
export function readAskId(repo: string): string | null {
  const key = askKey(repo)
  let raw: string | null = askMemory.get(key) ?? null
  try {
    raw = window.sessionStorage.getItem(key) ?? raw
  } catch {
    // storage is closed: the copy in memory stands
  }
  return raw && /^[A-Za-z0-9_-]{1,64}$/.test(raw) ? raw : null
}

export function writeAskId(repo: string, id: string): void {
  askMemory.set(askKey(repo), id)
  try {
    window.sessionStorage.setItem(askKey(repo), id)
  } catch {
    // storage is closed or full: it is kept in memory for this page
  }
}

export function dropAskId(repo: string): void {
  askMemory.delete(askKey(repo))
  try {
    window.sessionStorage.removeItem(askKey(repo))
  } catch {
    // storage is closed: nothing was kept there
  }
}
