// The Lab list's words and groups (#1418). Pure: verdicts, counts and estimates come from the server; this file only chooses
// the words for them. docs/lab.md has the states and the verdicts.
import { formatCost } from '@/lib/format-run'
import { friendlyModel } from '@/lib/models'
import type { LabChange, LabDecision, LabEstimate, LabEstimateSide, LabExperimentDetail, LabListItem, LabPauseCode, LabSide, LabSides, LabVerdict } from '@/lib/api/types'
import limits from './limits.json'

export type GroupKey = 'waits' | 'running' | 'drafts' | 'ended'
export interface Group { key: GroupKey; title: string; items: LabListItem[] }

export const GROUP_TITLE: Record<GroupKey, string> = { waits: 'Waits for you', running: 'Running now', drafts: 'Drafts', ended: 'Ended' }

/** The Ended group shows this many rows, then "Show N more of M" (R75). */
export const ENDED_SHOWN = 20

const isSelfCheck = (e: Pick<LabListItem, 'self_check'>) => e.self_check !== ''

/** Waiting ones first, then counted Trials that need a decision (a counted self-check has nothing to decide, and neither has an Explore: it has no verdict, #1464). */
const group = (e: LabListItem): GroupKey => {
  if (e.state === 'waiting' || (e.state === 'counted' && !isSelfCheck(e) && e.mode === 'trial')) return 'waits'
  if (e.state === 'running' || e.state === 'paused') return 'running'
  if (e.state === 'draft') return 'drafts'
  return 'ended'
}

/** Inside a group: newest `updated` first, then the higher number. Waiting rows come before counted ones in "Waits for you". */
const order = (a: LabListItem, b: LabListItem) => {
  const rank = (e: LabListItem) => (e.state === 'waiting' ? 0 : 1)
  return rank(a) - rank(b) || (a.updated < b.updated ? 1 : a.updated > b.updated ? -1 : 0) || b.id - a.id
}

/** The four groups in their order; a group without rows is left out. */
export function groupExperiments(items: LabListItem[]): Group[] {
  const keys: GroupKey[] = ['waits', 'running', 'drafts', 'ended']
  return keys
    .map((key) => ({ key, title: GROUP_TITLE[key], items: items.filter((e) => group(e) === key).sort(order) }))
    .filter((g) => g.items.length > 0)
}

export type ChipKind = 'solid' | 'tint' | 'dashed' | 'plain'
export interface Chip { label: string; kind: ChipKind }

/** Waits for you is solid, Running a tinted outline, Draft and On hold dashed, Ended, Decided and Stopped plain (R68). */
export function chipOf(e: Pick<LabListItem, 'state' | 'pause_code'>): Chip {
  switch (e.state) {
    case 'waiting': return { label: 'Waits for you', kind: 'solid' }
    case 'running': return { label: 'Running', kind: 'tint' }
    case 'paused': return { label: e.pause_code === 'budget' || e.pause_code === 'no_runner' || e.pause_code === 'error' ? 'Paused' : 'On hold', kind: 'dashed' }
    case 'draft': return { label: 'Draft', kind: 'dashed' }
    case 'counted': return { label: 'Ended', kind: 'plain' }
    case 'decided': return { label: 'Decided', kind: 'plain' }
    case 'stopped': return { label: 'Stopped', kind: 'plain' }
  }
}

/** Why a paused experiment waits, per code of the server (docs/lab.md "Budget"); an unknown code shows the server's words. */
const PAUSE_LINE: Record<string, string> = {
  usage_limit: 'Waiting for the usage limit',
  ticket: 'Waiting for a ticket',
  hours: "Waiting for the Lab's hours",
  experiment: 'Waiting for another experiment',
  budget: 'Paused, the budget is not enough',
  no_runner: 'Paused, mifal cannot run this kind of experiment yet',
  docker: 'Waiting for Docker',
  error: 'Paused after an error',
}

/** The name of a verdict as the guide gives it. `leaning` reads the server's `leans` (sent when lower is better), else the sign of `mean_difference`; it never computes one. */
export function verdictName(verdict: LabVerdict, result: LabListItem['result']): string {
  switch (verdict) {
    case 'clear': return 'Clear difference'
    case 'leaning': {
      if (result?.leans === 'a') return 'Leaning to A'
      if (result?.leans === 'b') return 'Leaning to B'
      const d = result?.mean_difference
      return typeof d === 'number' && d > 0 ? 'Leaning to B' : typeof d === 'number' && d < 0 ? 'Leaning to A' : 'Leaning'
    }
    case 'no_difference_seen': return 'No difference seen'
    case 'worse': return 'B is worse'
    case 'not_proven': return 'Not proven'
  }
}

/** The self-check shows whether the Lab can be trusted: two equal sides must show no difference (docs/lab.md "The self-check"). */
export function selfCheckName(verdict: LabVerdict): string {
  if (verdict === 'no_difference_seen') return 'Self-check passed'
  if (verdict === 'clear' || verdict === 'worse') return 'Self-check failed'
  return 'Self-check not proven'
}

/** One plain line of what the experiment is doing or what it found. */
export function statusLine(e: Omit<LabListItem, 'spent_usd'>): string {
  switch (e.state) {
    case 'draft': return 'Draft'
    case 'waiting': return 'Needs your approval'
    case 'running': return e.progress ? `${e.progress.counted} of ${e.progress.tickets} tickets done` : 'Running'
    case 'paused': return PAUSE_LINE[e.pause_code] ?? (e.pause_reason || 'On hold')
    case 'stopped': return 'Stopped, no verdict'
    case 'counted':
    case 'decided': {
      if (!e.verdict) return e.state === 'counted' ? 'Ended' : 'Decided'
      const name = isSelfCheck(e) ? selfCheckName(e.verdict) : verdictName(e.verdict, e.result)
      return e.state === 'counted' && !isSelfCheck(e) ? `${name}. Needs your decision` : name
    }
  }
}

/** "up to $26.00" or "no limit set yet" before it runs; "$9.84 of $14.00" after. */
export function costLine(e: Pick<LabListItem, 'state' | 'budget_usd' | 'spent_usd'>): string {
  const budget = e.budget_usd
  if (e.state === 'draft' || e.state === 'waiting') return budget == null ? 'no limit set yet' : `up to ${formatCost(budget)}`
  return budget == null ? formatCost(e.spent_usd) : `${formatCost(e.spent_usd)} of ${formatCost(budget)}`
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "23 Dec 2026", in UTC so the same experiment reads the same everywhere; '' for an unreadable date. */
export function formatLabDate(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`
}

/** The five verdicts of the guide beside the list (the pane with nothing selected). */
export const VERDICT_GUIDE: { name: string; text: string }[] = [
  { name: 'Clear difference', text: "The whole range is on B's side of zero, and the gain is large enough to matter." },
  { name: 'Leaning to B', text: 'B looks better, but the range still touches zero. Repeat it before you rely on it.' },
  { name: 'No difference seen', text: 'Any difference is smaller than the smallest one worth having.' },
  { name: 'B is worse', text: "The whole range is on A's side of zero. The change does harm." },
  { name: 'Not proven', text: 'The range is so wide that B could be better or worse. It needs more tickets.' },
]

// -- the plan in plain words (#1419) ------------------------------------------------------------------------------------------
// The server resolves and judges; these functions only choose the words (docs/lab.md "The page").

const EFFORT_NAME: Record<string, string> = { low: 'Low effort', medium: 'Medium effort', high: 'High effort', xhigh: 'Extra high effort', max: 'Max effort' }

/** "High effort", "Extra high effort"; an unknown word as it is. */
export function effortName(effort: string | null | undefined): string {
  return effort ? (EFFORT_NAME[effort] ?? `${effort[0].toUpperCase()}${effort.slice(1)} effort`) : ''
}

const lower = (s: string) => (s ? `${s[0].toLowerCase()}${s.slice(1)}` : s)

/** The side of the change as the plan wrote it, when the server gave no resolved sides. */
function rawSide(change: LabChange, which: 'a' | 'b'): LabSide {
  const v = change[which]
  if (v && typeof v === 'object') {
    const o = v as { model?: unknown; effort?: unknown }
    return { model: typeof o.model === 'string' ? o.model : null, effort: typeof o.effort === 'string' ? o.effort : null }
  }
  if (typeof v !== 'string') return { model: null, effort: null }
  return change.field === 'planner_effort' ? { model: null, effort: v } : { model: v, effort: null }
}

/** The setting of a change this file does not know (#1460), as the server's side holds it or the plan wrote it: "max turns 20", or the bare value. */
function ownSetting(change: LabChange, side: LabSide | undefined, which: 'a' | 'b'): string {
  const own = Object.entries(side ?? {}).filter(([k, v]) => k !== 'model' && k !== 'effort' && v !== null && v !== undefined)
  if (own.length > 0) return own.map(([k, v]) => `${k.replace(/_/g, ' ')} ${String(v)}`).join(', ')
  const raw = change[which]
  return typeof raw === 'string' || typeof raw === 'number' || typeof raw === 'boolean' ? String(raw) : ''
}

/** What differs on one side, by the field that names it: "High effort", a model name, or a model name with its effort. '' without a change.
 *  A change this file does not know shows its raw value. */
export function sideName(change: LabChange | null, sides: LabSides | null, which: 'a' | 'b'): string {
  if (!change || !change.field) return ''
  if (change.field === 'own_command') return which === 'a' ? 'Command A' : 'Command B' // a bring-your-own test: never the whole command (#1465)
  const side = sides?.[which] ?? rawSide(change, which)
  const model = friendlyModel(side.model)
  switch (change.field) {
    case 'planner_effort': return effortName(side.effort)
    case 'planner_model': return model
    case 'planner_model_effort': return side.model || side.effort ? [model, lower(effortName(side.effort))].filter(Boolean).join(', ') : ''
    case 'planner_brain_notes': {
      const on = sides?.[which].brain_notes ?? change[which]
      return on === true ? 'With the brain notes' : on === false ? 'Without the brain notes' : ''
    }
    case 'planner_instructions': {
      const raw = change[which]
      const label = sides?.[which].instructions ?? (raw && typeof raw === 'object' ? (raw as { instructions?: unknown }).instructions : null)
      return typeof label === 'string' ? `Instructions: ${label}` : ''
    }
    case 'planner_turns': {
      const n = sides?.[which].max_turns ?? change[which]
      return typeof n === 'number' ? `At most ${n} turns` : ''
    }
    default: return ownSetting(change, sides?.[which], which)
  }
}

/** "High effort against medium effort": B against A. A self-check says its two sides are equal. */
export function comparisonLine(e: Pick<LabExperimentDetail, 'change' | 'sides' | 'self_check'>): string {
  if (e.change?.field === 'own_command') return 'Command B against command A' // a bring-your-own test (#1465)
  const a = sideName(e.change, e.sides, 'a')
  const b = sideName(e.change, e.sides, 'b')
  if (e.self_check) return `Two equal sides, ${lower(a || 'both the same')}`
  return a && b ? `${b} against ${lower(a)}` : ''
}

/** What both sides share. A setting is named only when the server's sides have it equal on both. */
export function sameOnBothLine(change: LabChange | null, sides: LabSides | null): string {
  const held: string[] = []
  if (sides && change?.field !== 'planner_model_effort') {
    if (change?.field === 'planner_effort' && sides.a.model && sides.a.model === sides.b.model) held.push(friendlyModel(sides.a.model))
    if (change?.field === 'planner_model' && sides.a.effort && sides.a.effort === sides.b.effort) held.push(lower(effortName(sides.a.effort)))
    if (change?.field === 'planner_brain_notes' || change?.field === 'planner_instructions' || change?.field === 'planner_turns') {
      if (sides.a.model && sides.a.model === sides.b.model) held.push(friendlyModel(sides.a.model))
      if (sides.a.effort && sides.a.effort === sides.b.effort) held.push(lower(effortName(sides.a.effort)))
    }
  }
  return `The same on both sides: ${['the Planner', ...held, 'the tickets and the code they start from'].join(', ')}.`
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** "20, each planned once per side". '' when the number is not filled in. */
export function ticketsLine(tickets: number | null): string {
  return tickets == null ? '' : `${tickets}, each planned once per side`
}

/** The planned looks plus the end of the plan, once each: 24 tickets with looks at 10 and 20 read "After 10, 20 and 24 tickets". */
export function looksLine(looks: number[], tickets: number | null): string {
  const all = [...new Set([...looks, ...(tickets ? [tickets] : [])])].sort((a, b) => a - b)
  if (all.length === 0) return ''
  const list = all.length === 1 ? String(all[0]) : `${all.slice(0, -1).join(', ')} and ${all[all.length - 1]}`
  return `After ${list} ${all[all.length - 1] === 1 ? 'ticket' : 'tickets'}`
}

/** 0.05 -> "5 points of file match": the fraction x 100, one decimal. A measure with another unit is shown as it is: "0.5 minutes". '' when none was set. */
export function minDifferenceLine(min: number | null, measure: string, unit = 'fraction'): string {
  if (min == null) return ''
  if (unit !== 'fraction') return `${Math.round(min * 100) / 100} ${unit}`
  const points = Math.round(min * 100 * 10) / 10
  return `${plural(points, 'point', 'points')} of ${(measure || 'file_match').replace(/_/g, ' ')}`
}

/** "About $19.92 and 3.5 hours". With no figure the server's own words. */
export function estimateLine(est: LabEstimate): string {
  if (est.usd == null) return est.text
  return `About ${formatCost(est.usd)}${est.hours == null ? '' : ` and ${est.hours} hours`}`
}

/** "A: $0.51 a plan, from 34 earlier plans with this model": where the figure of one side comes from. */
export function estimateSideLine(label: 'A' | 'B', s: LabEstimateSide): string {
  switch (s.basis) {
    case 'history': return `${label}: ${formatCost(s.usd)} a plan, from ${plural(s.samples, 'earlier plan', 'earlier plans')} with this model`
    case 'price_ratio': return `${label}: ${formatCost(s.usd)} a plan, too few earlier plans, so worked out from the price of the model`
    case 'none': return `${label}: no earlier plans to go on`
  }
}

const MISSING_WORDS: Record<string, string> = {
  question: 'the question', background: 'what is known already', h1: 'what you expect', h0: 'what it means if the change does nothing',
  change: 'the one change', main_measure: 'what is measured', tickets: 'the number of tickets', budget_usd: 'the most it may spend',
}

/** "the question, the number of tickets and the most it may spend": plain words for the keys the server says a draft lacks. */
export function missingWords(keys: string[]): string {
  const words = keys.map((k) => MISSING_WORDS[k] ?? k.replace(/_/g, ' '))
  return words.length <= 1 ? (words[0] ?? '') : `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]}`
}

/** When it starts: after the experiment that is running now, else by itself once no ticket needs Claude. */
export function startLine(items: LabListItem[] | undefined, id: number): string {
  const other = items?.find((e) => e.state === 'running' && e.id !== id)
  return other ? `It starts after experiment ${other.id} ends.` : 'It starts by itself when no ticket needs Claude.'
}

// -- the decision (#1422) ---------------------------------------------------------------------------------------------------------

export const DECISIONS: readonly LabDecision[] = ['adopted', 'rejected', 'new_experiment']

/** "Use high effort", "Use <model name>", "Keep medium effort", "Test it again before deciding"; "Use B" and "Keep A" when the sides are unknown. */
export function decisionTitle(e: Pick<LabExperimentDetail, 'change' | 'sides'>, d: LabDecision): string {
  if (d === 'new_experiment') return 'Test it again before deciding'
  const which = d === 'adopted' ? 'b' : 'a'
  const name = sideName(e.change, e.sides, which)
  const word = d === 'adopted' ? 'Use' : 'Keep'
  if (!name) return `${word} ${which.toUpperCase()}`
  return `${word} ${e.change?.field === 'planner_effort' ? lower(name) : name}` // an effort reads as a phrase, a model keeps its capitals
}

/** The line under a choice. */
export function decisionText(d: LabDecision, own = false): string {
  switch (d) {
    case 'adopted': return 'That is side B, the change.'
    case 'rejected': return 'That is side A, as it is now.'
    case 'new_experiment': return 'Nothing is settled yet.' + (own ? '' : ' You can repeat it on other tickets.')
  }
}

export const DECISION_HINT = 'A saved decision cannot be changed later. It only writes your decision down and does not change the settings of the Planner.'
export const OWN_DECISION_HINT = 'A saved decision cannot be changed later. It only writes your decision down and does not change your code.'
export const REPEAT_HINT = 'Repeat opens a new form with this plan filled in. Nothing is saved or spent yet.'

// -- the run (#1420) ----------------------------------------------------------------------------------------------------------
// Why a running experiment waits or is paused, in plain words. The server's reason says what happens; the page adds what the owner
// can do. A budget pause never shows the server's own text: it names command-line steps.

/** The server's reason as a sentence: first letter up, a full stop at the end ('' stays ''). */
function sentence(reason: string): string {
  const t = reason.trim()
  if (!t) return ''
  const up = `${t[0].toUpperCase()}${t.slice(1)}`
  return /[.!?]$/.test(up) ? up : `${up}.`
}

/** The pauses that end by themselves: the owner has nothing to do. The others (budget, no runner, error) need the owner. */
export const SELF_RESOLVING: readonly LabPauseCode[] = ['usage_limit', 'ticket', 'hours', 'experiment', 'docker']

/** A pause the owner has to act on: the experiment does not go on by itself. */
export const needsOwner = (code: LabPauseCode): boolean => code === 'budget' || code === 'no_runner' || code === 'error'

/** The largest budget an experiment may have (limits.json); an experiment at it can only be stopped. */
export const BUDGET_LIMIT = limits.budget_max_usd

/** True when the budget pause can be answered with a larger budget. */
export const canRaiseBudget = (e: Pick<LabExperimentDetail, 'pause_code' | 'budget_usd'>): boolean =>
  e.pause_code === 'budget' && (e.budget_usd ?? 0) < BUDGET_LIMIT

/** The plain sentence under the title of a pause box: why it waits and what happens next. Empty when the experiment is not paused. */
export function pauseSentence(e: Pick<LabExperimentDetail, 'state' | 'pause_code' | 'pause_reason' | 'budget_usd' | 'budget' | 'jobs' | 'replicates'>): string {
  if (e.state !== 'paused') return ''
  const reason = sentence(e.pause_reason)
  switch (e.pause_code) {
    case 'usage_limit': return `${reason || "Claude's usage limit is reached."} The experiment goes on by itself after that.`.trim()
    case 'ticket': return `${reason || 'A ticket needs Claude.'} Your tickets go first, and the experiment goes on by itself after that.`
    case 'hours': return `${reason || "It is outside the Lab's hours."} It goes on by itself when they start.`
    case 'experiment': return `${reason || 'Another experiment has the Lab.'} Only one experiment runs at a time, so this one goes on when the Lab is free.`
    case 'docker': return `${reason || 'Docker is not running.'} Start Docker, and the experiment goes on by itself: nothing was lost and no try was used.`
    case 'error': return `${reason || 'It failed three times in a row.'} mifal tries again every few minutes and goes on by itself when the error is gone. Stop it if it stays.`
    case 'no_runner': return 'This version of mifal has no way to run it. Update mifal, or stop the experiment.'
    case 'budget': {
      const used = e.budget ? e.budget.spent_usd + e.budget.held_usd : null
      const next = e.jobs.items.find((j) => j.status === 'open')
      const figures = e.budget_usd == null || used == null ? '' : `: ${formatCost(used)} of ${formatCost(e.budget_usd)} is used${next ? `, and the next plan may cost up to ${formatCost(next.max_usd)}` : ''}`
      const lead = `This experiment's own budget is not enough${figures}.`
      const what = e.replicates != null ? 'replication' : 'version'
      if (canRaiseBudget({ pause_code: e.pause_code, budget_usd: e.budget_usd })) return `${lead} Stop it, or make a new ${what} with a larger budget. A new ${what} starts from the beginning.`
      return `${lead} The budget is already at the most there is, ${formatCost(BUDGET_LIMIT)}, so it can only be stopped.`
    }
    default: return reason
  }
}

/** The Verdict step while the experiment runs: nothing of the result or the plans is shown, and nothing is asked for them (R43, R92). */
export const VERDICT_CLOSED = 'Opens when the experiment ends. Until then the result and the plans stay closed, so a lucky start cannot mislead anyone.'
