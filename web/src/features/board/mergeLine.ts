import type { BoardCard } from '@/lib/api/types'

/** The ETA needs this many completed turns of history before it is shown. */
export const MIN_TURNS = 3
/** …and uses the median of the last this many. */
export const MAX_TURNS = 10

export type StepId = 'rebase' | 'tests' | 'ci' | 'merge' | 'deploy' | 'verify'
export type StepStatus = 'done' | 'current' | 'failed' | 'skipped' | 'todo'

export const STEP_LABEL: Record<StepId, string> = {
  rebase: 'Rebase', tests: 'Tests', ci: 'CI', merge: 'Merge', deploy: 'Deploy', verify: 'Verify',
}

/** The step of the steps row a `merge_step` belongs to. */
const ROW_STEP: Record<string, StepId> = {
  rebase: 'rebase', resolve: 'rebase', tests: 'tests', fix: 'tests', push: 'ci', ci: 'ci',
  merging: 'merge', deploy: 'deploy', verify: 'verify',
}

/** Icon-less metadata per `merge_step`: the aria label of its icon. */
export const STEP_ARIA: Record<string, string> = {
  rebase: 'Rebasing', resolve: 'Coder resolving a conflict', tests: 'Running tests', fix: 'Coder fixing tests',
  push: 'Pushing', ci: 'Waiting for CI', merging: 'Merging', deploy: 'Deploying', verify: 'Verifying', paused: 'Paused',
  queued: 'Queued', stepped_aside: 'Stepped aside',
}

/** `ciMerge` (`tests_in: ci`, #852): the tests only run in CI, so the row has no Tests entry and a Fix round belongs to CI. */
export function stepsRow(card: Pick<BoardCard, 'merge_step' | 'merge_state' | 'merge_steps'>, prodVerify: boolean, skipped: StepId[] = [], ciMerge = false): { id: StepId; status: StepStatus }[] {
  const all: StepId[] = prodVerify ? ['rebase', 'tests', 'ci', 'merge', 'deploy', 'verify'] : ['rebase', 'tests', 'ci', 'merge']
  const ids = ciMerge ? all.filter((id) => id !== 'tests') : all
  const step = card.merge_step ?? ''
  const cur = ciMerge && (step === 'tests' || step === 'fix') ? 'ci' : (ROW_STEP[step] ?? null)
  const at = cur ? ids.indexOf(cur) : -1
  const failed = card.merge_state === 'merge_failed' || card.merge_state === 'sha_mismatch'
  const recorded = card.merge_steps ?? {}
  return ids.map((id, i) => {
    if (skipped.includes(id)) return { id, status: 'skipped' }
    // what the stage recorded wins for a step it finished (a failure of an earlier step shows after the turn moved on)
    const done = recorded[id]
    if (i !== at && (done === 'failed' || done === 'skipped' || (done === 'done' && i < at))) return { id, status: done }
    if (at < 0) return { id, status: 'todo' }
    if (i < at) return { id, status: 'done' }
    if (i === at) return { id, status: failed ? 'failed' : 'current' }
    return { id, status: 'todo' }
  })
}

export function minutes(startedAt: string | null | undefined, now: number): number | null {
  if (!startedAt) return null
  const t = Date.parse(startedAt)
  return Number.isNaN(t) ? null : Math.max(0, Math.floor((now - t) / 60_000))
}

export function median(values: number[]): number | null {
  const v = values.slice(-MAX_TURNS).filter((x) => Number.isFinite(x) && x >= 0).sort((a, b) => a - b)
  if (v.length === 0) return null
  const mid = Math.floor(v.length / 2)
  return v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2
}

/** Median of the last 10 completed turns, or null until there are 3. */
export function medianTurn(turnSeconds: number[] | undefined): number | null {
  const last = (turnSeconds ?? []).slice(-MAX_TURNS)
  return last.length < MIN_TURNS ? null : median(last)
}

/** Seconds until the card's turn is over: what remains of the current turn plus one median per turn ahead of it. */
export function etaSeconds(turnSeconds: number[] | undefined, pos: number, elapsedInTurnS: number): number | null {
  const med = medianTurn(turnSeconds)
  if (med == null || pos < 1) return null
  return Math.max(0, med - elapsedInTurnS) + med * (pos - 1)
}

export function formatEta(seconds: number | null): string | null {
  if (seconds == null) return null
  const m = Math.max(1, Math.round(seconds / 60))
  if (m < 60) return `~${m}m`
  const h = Math.floor(m / 60)
  const r = m % 60
  return r ? `~${h}h ${r}m` : `~${h}h`
}

function ordinal(n: number): string {
  const s = ['th', 'st', 'nd', 'rd']
  const v = n % 100
  return `${n}${s[(v - 20) % 10] ?? s[v] ?? s[0]}`
}

/** ETA text of a card in line (null while history is too short). `headStartedAt` = when the turn in progress began. */
export function cardEta(card: BoardCard, turnSeconds: number[] | undefined, now: number, headStartedAt?: string | null): string | null {
  if (card.merge_line_pos == null) return null
  const startedMin = minutes(card.merge_line_pos === 1 ? (headStartedAt ?? card.merge_step_started_at) : headStartedAt, now)
  return formatEta(etaSeconds(turnSeconds, card.merge_line_pos, startedMin != null ? startedMin * 60 : 0))
}

/** When the turn in progress began (the card at the head of the line, if it is running a step). */
export function headStartedAt(cards: BoardCard[]): string | null {
  const head = cards.find((c) => c.merge_line_pos === 1)
  return head && inTurn(head) ? (head.merge_step_started_at ?? null) : null
}

/** The `tests_in: ci` wording of a step (null = same as for a local repo). */
function ciStepText(card: BoardCard, turnSeconds: number[] | undefined, m: number | null): string | null {
  switch (card.merge_step ?? '') {
    case 'rebase': return 'Rebasing'
    case 'ci': {
      const hit = /^(?:Waiting for )?CI: (.+?) · (\d+)m/.exec(card.merge_detail ?? '')
      const med = medianTurn(turnSeconds)
      const typical = med != null ? ` of ~${Math.max(1, Math.round(med / 60))}m` : ''
      if (hit) return `CI: ${hit[1]} · ${hit[2]}m${typical}`
      return `CI running${m != null ? ` ${m}m` : ''}`
    }
    case 'tests':
    case 'fix': {
      const place = card.merge_line_pos != null ? ` (keeps place #${card.merge_line_pos})` : ''
      return `CI red: back to the Coder${place}`
    }
    case 'merging': return 'Merging'
    case 'verify': return 'Verifying'
    default: return null
  }
}

/** The live step of a card in its turn: "Coder resolving a conflict · 2m", "CI: test · 4m of ~9m". */
export function stepText(card: BoardCard, turnSeconds: number[] | undefined, now: number, ciMerge = false): string {
  const step = card.merge_step ?? ''
  const m = minutes(card.merge_step_started_at, now)
  const suffix = m != null ? ` · ${m}m` : ''
  if (ciMerge) {
    const text = ciStepText(card, turnSeconds, m)
    if (text != null) return text
  }
  switch (step) {
    case 'rebase': return `Rebasing on main${suffix}`
    case 'resolve': return `Coder resolving a conflict${suffix}`
    case 'tests': return `Tests near the change${suffix}`
    case 'fix': return `Coder fixing a failing test${suffix}`
    case 'push': return `Pushing${suffix}`
    case 'ci': {
      const hit = /^(?:Waiting for )?CI: (.+?) · (\d+)m/.exec(card.merge_detail ?? '')
      const med = medianTurn(turnSeconds)
      const typical = med != null ? ` of ~${Math.max(1, Math.round(med / 60))}m` : ''
      if (hit) return `CI: ${hit[1]} · ${hit[2]}m${typical}`
      return `CI${m != null ? ` · ${m}m${typical}` : ''}`
    }
    case 'merging': return 'Merging'
    case 'deploy': return `Deploying${suffix}`
    case 'verify': return `Verifying${suffix}`
    case 'paused': return 'Paused: main is red'
    default: return STEP_ARIA[step] ?? 'In progress'
  }
}

/** A card that waits for its base PR ("after #N, stacked") or whose base merged and moves onto main ("#N merged: moving onto main"). */
export function isStackedDetail(detail: string | null | undefined): boolean {
  return /, stacked$|moving onto main$/.test(detail ?? '')
}

/** The step of a card in its turn without the elapsed minutes: what a screen reader hears when the step changes. */
export function stepLabel(card: BoardCard, ciMerge = false): string {
  return stepText({ ...card, merge_step_started_at: null }, undefined, 0, ciMerge).replace(/ · \d+m.*$/, '')
}

/** What a card waiting in the line says; null when it is not waiting. */
export function waitingText(card: BoardCard, turnSeconds: number[] | undefined, now: number, headStarted?: string | null, ciMerge = false): string | null {
  const detail = card.merge_detail ?? ''
  if (card.merge_step === 'stepped_aside') {
    const reason = detail.replace(/^Stepped aside:\s*/, '').replace(/\s*Retries at its next turn\.?$/, '').replace(/[.;]\s*$/, '')
    return `Stepped aside${reason ? `: ${reason}` : ''}; tries again at its turn`
  }
  if (ciMerge && card.merge_step === 'fix') return stepText(card, turnSeconds, now, true)  // red CI: the Coder fixes it, the place is kept
  if (isStackedDetail(detail)) return `Queued · ${detail}`
  if (card.merge_line_pos === 1 && card.merge_step === 'queued') return 'Next in line'
  if (card.merge_line_pos == null || card.merge_line_pos < 2) return null
  const after = card.merge_line_after != null ? ` (after #${card.merge_line_after})` : ''
  const eta = cardEta(card, turnSeconds, now, headStarted)
  if (ciMerge) return `In line #${card.merge_line_pos}${after}${eta ? ` · ${eta}` : ''}`
  return `Queued · ${ordinal(card.merge_line_pos)}${after}${eta ? ` · ${eta}` : ''}`
}

/** The cards in the merge line, in order. */
export function lineCards(cards: BoardCard[]): BoardCard[] {
  return cards.filter((c) => c.merge_line_pos != null).sort((a, b) => (a.merge_line_pos ?? 0) - (b.merge_line_pos ?? 0) || a.number - b.number)
}

/** A card in turn runs a step; one at the head with `queued`/`stepped_aside` is waiting. */
export function inTurn(card: BoardCard): boolean {
  return card.merge_line_pos === 1 && !['queued', 'stepped_aside'].includes(card.merge_step ?? 'queued')
}
