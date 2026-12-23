import type { Challenge, ChallengeBudget, ChallengeOutcome, ChallengeState, ChallengeTarget, Ruling } from '@/lib/api/types'

export const TARGETS: readonly ChallengeTarget[] = ['brain', 'run', 'setup', 'owner']
/** The filter chips name the four places a doubt can point at. */
export const TARGET_LABEL: Record<ChallengeTarget, string> = { brain: 'Brain', run: 'Runs', setup: 'Setup', owner: 'You' }

export const COLUMNS: readonly ChallengeState[] = ['new', 'testing', 'your_call', 'applied', 'closed']
export const COLUMN_LABEL: Record<ChallengeState, string> = { new: 'New', testing: 'Testing', your_call: 'Your call', applied: 'Applied', closed: 'Closed' }

export const OUTCOME_LABEL: Record<ChallengeOutcome, string> = {
  worked: 'Worked', did_not_work: 'Did not work', dismissed: 'Dismissed', not_proven: 'Not proven',
}
/** The pill of a closed card: the outcome, or Undone for a change the owner took back. */
export const closedLabel = (c: Pick<Challenge, 'outcome' | 'effect'>): string => (wasUndone(c) ? 'Undone' : c.outcome ? OUTCOME_LABEL[c.outcome] : 'Closed')

export const EVIDENCE_LABEL: Record<number, string> = { 1: 'Data', 2: 'Fact check', 3: 'Replay' }

/** From this share of the cap the meter is "near". */
export const NEAR_CAP = 0.8

export type MeterLevel = 'under' | 'near' | 'at'

/** The meter's state: at the cap (or blocked by the server), near it from 80%, else under. */
export function meterLevel(b: Pick<ChallengeBudget, 'cap_usd' | 'spent_usd' | 'blocked'>): MeterLevel {
  if (b.blocked || b.cap_usd <= 0 || b.spent_usd >= b.cap_usd) return 'at'
  return b.spent_usd >= b.cap_usd * NEAR_CAP ? 'near' : 'under'
}

export const usd = (n: number): string => `$${n.toFixed(2)}`

export const isMoneyUnit = (unit: string) => unit.startsWith('$') || unit.startsWith('USD')
const isMoney = isMoneyUnit

/** "Cost today" of a card: a money unit ("$ a week") reads as dollars, any other unit follows the number. */
export function costLabel(c: Pick<Challenge, 'cost_amount' | 'cost_unit'>): string {
  if (c.cost_amount == null) return c.cost_unit || 'not measured'
  const amount = Number.isInteger(c.cost_amount) ? String(c.cost_amount) : c.cost_amount.toFixed(2)
  if (isMoney(c.cost_unit)) return `$${amount} ${c.cost_unit.replace(/^(\$|USD)\s*/, '')}`.trim()
  return `${amount} ${c.cost_unit}`.trim()
}

export type CostKind = 'measured' | 'estimated' | 'unknown'

/** The short forms of a money unit: "$ a week" is "$38.40/wk". */
const PER: Record<string, string> = { 'a week': '/wk', 'a day': '/day', 'a month': '/mo', 'a run': '/run', 'a round': '/round', 'a ticket': '/ticket' }

/**
 * #1312 D9: the one cost chip of a card. No amount is "cost not known yet" (all real cards today). A unit that ends in "est."
 * is an estimate. A money unit without it is measured; another unit (a count of rounds, say) is only an estimate, and it
 * follows the number as it is. Money always has two decimals.
 */
export function costChip(c: Pick<Challenge, 'cost_amount' | 'cost_unit'>): { kind: CostKind; text: string } {
  if (c.cost_amount == null) return { kind: 'unknown', text: 'cost not known yet' }
  const estUnit = /\best\.?$/i.test(c.cost_unit.trim())
  const unit = c.cost_unit.trim().replace(/\s*\best\.?$/i, '')
  if (isMoney(c.cost_unit)) {
    const per = unit.replace(/^(\$|USD)\s*/, '')
    const text = `$${c.cost_amount.toFixed(2)}${PER[per] ?? (per ? ` ${per}` : '')}`
    return estUnit ? { kind: 'estimated', text: `≈${text} est.` } : { kind: 'measured', text }
  }
  const n = Number.isInteger(c.cost_amount) ? String(c.cost_amount) : c.cost_amount.toFixed(2)
  return { kind: 'estimated', text: `≈${n} ${unit} est.`.replace(/\s+/g, ' ') }
}

/** Dollars of a card's cost, for ranking: only money units count; other units rank after every priced card. */
export function costRank(c: Pick<Challenge, 'cost_amount' | 'cost_unit'>): number {
  return c.cost_amount != null && isMoney(c.cost_unit) ? c.cost_amount : -1
}

/** The list view: highest cost today first, ties newest first. */
export function rankByCost(list: Challenge[]): Challenge[] {
  return [...list].sort((a, b) => costRank(b) - costRank(a) || b.created_at.localeCompare(a.created_at))
}

/** The column of a card: an undone card stands in Closed (#1312 D18), whatever state the server keeps for it. */
export const columnOf = (c: Pick<Challenge, 'state' | 'effect'>): ChallengeState => (wasUndone(c) ? 'closed' : c.state)

export function byColumn(list: Challenge[]): Record<ChallengeState, Challenge[]> {
  const out = Object.fromEntries(COLUMNS.map((s) => [s, [] as Challenge[]])) as Record<ChallengeState, Challenge[]>
  for (const c of list) out[columnOf(c)]?.push(c)
  for (const s of COLUMNS) out[s] = rankByCost(out[s]) // highest cost first, then newest (#1312 D4)
  return out
}

/** Done by the Challenger itself: an applied own action (it has Undo). */
export const doneByChallenger = (c: Challenge): boolean => c.state === 'applied' && c.proposal_kind === 'own_action'

export interface HeaderNumbers { open: number; waiting: number; proven: number }

/** Open (not closed), waiting for you (Your call), proven this month (closed as worked, in the month of `now`). */
export function headerNumbers(list: Challenge[], now: Date): HeaderNumbers {
  const month = now.toISOString().slice(0, 7)
  return {
    open: list.filter((c) => columnOf(c) !== 'closed').length,
    waiting: list.filter((c) => c.state === 'your_call').length,
    proven: list.filter((c) => c.state === 'closed' && c.outcome === 'worked' && c.updated_at.startsWith(month)).length,
  }
}

export const dayLabel = (iso: string | Date): string =>
  new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })

/** "20 Dec, 09:14" (UTC, like `dayLabel`). */
export const dayTimeLabel = (iso: string | Date): string =>
  `${dayLabel(iso)}, ${new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' })}`

/** Whole days from `from` to `now`, never below 0. */
export const daysSince = (from: string, now: Date): number => Math.max(0, Math.floor((now.getTime() - new Date(from).getTime()) / 86_400_000))

/** "Waiting 3 days for you": since the card came to Your call, else since it was opened. */
export const waitingLine = (c: Pick<Challenge, 'waiting_since' | 'created_at'>, now: Date): string => {
  const d = daysSince(c.waiting_since ?? c.created_at, now)
  return `Waiting ${d === 1 ? '1 day' : d === 0 ? 'less than a day' : `${d} days`} for you`
}

/** The cases of an owner card as the run numbers they came from: "#1102". Each evidence row is one case. */
export const caseNumbers = (c: Pick<Challenge, 'evidence'>): string[] =>
  [...new Set(c.evidence.filter((e) => e.type === 'run').map((e) => `#${e.ref.split('/')[0]}`))]

/** The card's name in the design and the CLI: ch-0145. */
export const chId = (id: number): string => `ch-${String(id).padStart(4, '0')}`

export const STATE_LABEL: Record<ChallengeState, string> = { new: 'New', testing: 'Testing', your_call: 'Your call', applied: 'Applied', closed: 'Closed' }

/** The ticket a draft files: its first sentence is the title, the whole draft and the trade are the body. */
export function draftOf(c: Pick<Challenge, 'id' | 'proposal_text' | 'trade'>): { title: string; body: string } {
  const first = c.proposal_text.split(/(?<=[.!?])\s|\n/)[0]?.trim() || `Challenge ch-${c.id}`
  const title = first.length > 90 ? `${first.slice(0, 89)}…` : first
  const body = [c.proposal_text, c.trade && `It costs: ${c.trade}`, `From Challenger card ch-${String(c.id).padStart(4, '0')}.`].filter(Boolean).join('\n\n')
  return { title, body }
}

/** A short draft shows whole; a long one must be read in full before Create ticket works (#1312 D15). */
export const draftFits = (d: { body: string }): boolean => d.body.length <= 420 && d.body.split('\n').length <= 8

export const cardRef = (id: number): string => `ch-${String(id).padStart(4, '0')}`

/** The own actions a card can carry, in words for the owner. */
export const ACTION_WORDS: Record<string, string> = {
  retire_note: 'Retire the note',
  filler_off: "Turn the note's filler off",
  filler_on: "Turn the note's filler on",
  queue_rewrite: 'Queue the note for a rewrite',
}

/**
 * The primary button's label, by what the card proposes. An own action in `your_call` is run by "Do it" (the card says what in
 * words); a setting is changed by the owner, so the button only says it was done. An own action with no `action` (an older
 * card) has no button.
 */
export function acceptLabel(c: Pick<Challenge, 'proposal_kind' | 'action'> & { target?: ChallengeTarget }): string | null {
  switch (c.proposal_kind) {
    case 'ticket_draft': return BUTTONS.create_ticket
    case 'setting_change': return BUTTONS.i_changed_it
    case 'own_action': return c.action ? BUTTONS.do_it : null
    default: return c.target === 'owner' ? BUTTONS.agree : BUTTONS.accept // #1281: an owner card without a proposal is answered with Agree
  }
}

/** Every button of a card, by name. The "?" next to the buttons explains each one: a name without a `BUTTON_HELP` text fails the build. */
export const BUTTONS = {
  create_ticket: 'Create ticket',
  do_it: 'Do it',
  i_changed_it: 'I changed it',
  agree: 'Agree',
  accept: 'Accept',
  look_closer: 'Look closer',
  dismiss: 'Dismiss…',
  undo: 'Undo',
} as const
export type ButtonKey = keyof typeof BUTTONS

/** What each button does, what it costs and whether it can be undone, in one short line (#1281). `{max}` is the look limit. */
export const BUTTON_HELP: Record<ButtonKey, string> = {
  create_ticket: 'Opens the proposed ticket on GitHub. Nothing is built until the ticket is started. The cost estimate is for a typical ticket, not this one.',
  do_it: 'Puts the note in line for a rewrite. The click is free, the rewrite uses a model later. You can undo it. The cost estimate is for a typical rewrite, not this one.',
  i_changed_it: 'Only records that you changed the setting yourself.',
  agree: 'Records your answer. Nothing else changes.',
  accept: 'Takes the proposal and records it. Nothing else changes by itself.',
  look_closer: 'A model reads one run of this card and adds what it finds. At most {max}. Changes nothing.',
  dismiss: 'Closes the card. Your reason is kept.',
  undo: 'Takes the change back.',
}

/** A run is in the evidence: only then can a look read it ("Look closer" is refused without one). */
export const hasRunEvidence = (c: Pick<Challenge, 'evidence'>): boolean => c.evidence.some((e) => e.type === 'run' && e.ref.includes('/'))

/** The buttons a card shows now, in the order of the actions bar. */
export function shownButtons(c: Pick<Challenge, 'state' | 'proposal_kind' | 'action' | 'target' | 'evidence' | 'effect'>): ButtonKey[] {
  const out: ButtonKey[] = []
  if (c.state === 'your_call') {
    const label = acceptLabel(c)
    const key = (Object.keys(BUTTONS) as ButtonKey[]).find((k) => BUTTONS[k] === label)
    if (key) out.push(key)
  }
  if (c.state === 'your_call' || c.state === 'new' || c.state === 'testing') {
    out.push('dismiss')
    if (hasRunEvidence(c)) out.push('look_closer')
  }
  if (c.state === 'applied' && (c.proposal_kind === 'own_action' || Boolean(c.effect))) out.push('undo')
  return out
}

/** The short caption of each column of the board (design #1197). */
export const COLUMN_CAPTION: Record<ChallengeState, string> = {
  new: 'Not tested yet', testing: 'Check running', your_call: 'Needs you', applied: 'Following through', closed: 'Last 30 days',
}

/** How many cards each filter chip shows: "All" and each target. */
export function filterCounts(list: Pick<Challenge, 'target'>[]): Record<ChallengeTarget | 'all', number> {
  const out: Record<ChallengeTarget | 'all', number> = { all: list.length, brain: 0, run: 0, setup: 0, owner: 0 }
  for (const c of list) out[c.target] += 1
  return out
}

/** The undone card: the Undo was recorded on its effect. */
export function wasUndone(c: Pick<Challenge, 'effect'>): boolean {
  return Boolean(c.effect?.undone_at)
}

/** A fact check ref on a card is the check's id once the server wrote it (older cards keep a description). */
export const factCheckId = (refs: string[]): number | null => {
  const r = refs.find((x) => /^\d+$/.test(x))
  return r ? Number(r) : null
}

/**
 * The owner card that raised a ruled pattern again: same pattern, a different card, still open, and its cases (one
 * evidence row each) at least double the ruling's `case_count`. That is the server's "facts changed a lot" rule.
 */
export const raisedAgain = (r: Ruling, owner: Challenge[]): Challenge | undefined =>
  r.revoked_at == null
    ? owner.find((c) => c.pattern_key === r.pattern_key && c.id !== r.challenge_id && c.state !== 'closed' && c.evidence.length >= 2 * r.case_count)
    : undefined

/** The cases a ruling's pattern has now: what the server keeps (`cases_now`), else the cases of the card that raised it again. */
export const casesNow = (r: Ruling, again: Challenge | undefined): number | null => r.cases_now ?? again?.evidence.length ?? null
