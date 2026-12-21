import type { Challenge, ChallengeBudget, ChallengeOutcome, ChallengeState, ChallengeTarget } from '@/lib/api/types'

export const TARGETS: readonly ChallengeTarget[] = ['brain', 'run', 'setup', 'owner']
/** The filter chips name the four places a doubt can point at. */
export const TARGET_LABEL: Record<ChallengeTarget, string> = { brain: 'Brain', run: 'Runs', setup: 'Setup', owner: 'You' }

export const COLUMNS: readonly ChallengeState[] = ['new', 'testing', 'your_call', 'applied', 'closed']
export const COLUMN_LABEL: Record<ChallengeState, string> = { new: 'New', testing: 'Testing', your_call: 'Your call', applied: 'Applied', closed: 'Closed' }

export const OUTCOME_LABEL: Record<ChallengeOutcome, string> = {
  worked: 'Worked', did_not_work: 'Did not work', dismissed: 'Dismissed', not_proven: 'Not proven',
}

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

/** Dollars of a card's cost, for ranking: only money units count; other units rank after every priced card. */
export function costRank(c: Pick<Challenge, 'cost_amount' | 'cost_unit'>): number {
  return c.cost_amount != null && isMoney(c.cost_unit) ? c.cost_amount : -1
}

/** The list view: highest cost today first, ties newest first. */
export function rankByCost(list: Challenge[]): Challenge[] {
  return [...list].sort((a, b) => costRank(b) - costRank(a) || b.created_at.localeCompare(a.created_at))
}

export function byColumn(list: Challenge[]): Record<ChallengeState, Challenge[]> {
  const out = Object.fromEntries(COLUMNS.map((s) => [s, [] as Challenge[]])) as Record<ChallengeState, Challenge[]>
  for (const c of list) out[c.state]?.push(c)
  return out
}

/** Done by the Challenger itself: an applied own action (it has Undo). */
export const doneByChallenger = (c: Challenge): boolean => c.state === 'applied' && c.proposal_kind === 'own_action'

export interface HeaderNumbers { open: number; waiting: number; proven: number }

/** Open (not closed), waiting for you (Your call), proven this month (closed as worked, in the month of `now`). */
export function headerNumbers(list: Challenge[], now: Date): HeaderNumbers {
  const month = now.toISOString().slice(0, 7)
  return {
    open: list.filter((c) => c.state !== 'closed').length,
    waiting: list.filter((c) => c.state === 'your_call').length,
    proven: list.filter((c) => c.state === 'closed' && c.outcome === 'worked' && c.updated_at.startsWith(month)).length,
  }
}

export const dayLabel = (iso: string | Date): string =>
  new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })

/** The card's name in the design and the CLI: ch-0145. */
export const chId = (id: number): string => `ch-${String(id).padStart(4, '0')}`
