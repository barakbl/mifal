// The Lab list's words and groups (#1418). Pure: verdicts, counts and estimates come from the server; this file only chooses
// the words for them. docs/lab.md has the states and the verdicts.
import { formatCost } from '@/lib/format-run'
import type { LabListItem, LabVerdict } from '@/lib/api/types'

export type GroupKey = 'waits' | 'running' | 'drafts' | 'ended'
export interface Group { key: GroupKey; title: string; items: LabListItem[] }

export const GROUP_TITLE: Record<GroupKey, string> = { waits: 'Waits for you', running: 'Running now', drafts: 'Drafts', ended: 'Ended' }

/** The Ended group shows this many rows, then "Show N more of M" (R75). */
export const ENDED_SHOWN = 20

const isSelfCheck = (e: LabListItem) => e.self_check !== ''

/** Waiting ones first, then counted Trials that need a decision (a counted self-check has nothing to decide). */
const group = (e: LabListItem): GroupKey => {
  if (e.state === 'waiting' || (e.state === 'counted' && !isSelfCheck(e))) return 'waits'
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
export function chipOf(e: LabListItem): Chip {
  switch (e.state) {
    case 'waiting': return { label: 'Waits for you', kind: 'solid' }
    case 'running': return { label: 'Running', kind: 'tint' }
    case 'paused': return { label: e.pause_code === 'budget' || e.pause_code === 'no_runner' ? 'Paused' : 'On hold', kind: 'dashed' }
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
}

/** The name of a verdict as the guide gives it. `leaning` reads the sign of the server's `mean_difference`; it never computes one. */
export function verdictName(verdict: LabVerdict, result: LabListItem['result']): string {
  switch (verdict) {
    case 'clear': return 'Clear difference'
    case 'leaning': {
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
export function statusLine(e: LabListItem): string {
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
export function costLine(e: LabListItem): string {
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
