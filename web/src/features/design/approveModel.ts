// The Approve step's grid: one card per screen, built from the screens list and the finish gate (pure, no fetching).
import type { FinishGate, Pin, ReviewBadgeName, ScreenStatus, ScreensState } from '@/lib/api/types'

export type CardFilter = 'all' | 'to-approve' | 'reopened' | 'no-shot' | 'not-needed'
export type CardKind = 'to-approve' | 'reopened' | 'no-shot' | 'not-needed' | 'approved'

export interface MissingShot { screen: string; state: string; why: string }
export interface ScreenCard {
  screen: string
  kind: CardKind
  /** the later version that reopened the screen ("v3"), when it was */
  reopenedBy: string | null
  reason: string
  openItems: number
  /** how many of the open changes the owner approved and that are not applied yet: Apply them first (#1413) */
  approvedItems: number
  /** the first reached state with a screenshot, and the version it comes from */
  file: string | null
  version: string
  missing: MissingShot[]
  /** the review badge of the screen (null: not reviewed) */
  review: ReviewBadgeName | null
}

const REOPENED = /^changed by (v\d+)/i

export function reopenedBy(s: Pick<ScreenStatus, 'reason' | 'status'>): string | null {
  if (s.status === 'approved' || s.status === 'not needed') return null
  return REOPENED.exec(s.reason)?.[1] ?? null
}

/** Whether the newest version has no screenshots to approve from (none taken, being taken, or the pass failed). A server
 * that does not say (`shots_status` absent) is trusted to list every state in the gate. */
export const shotsMissing = (screens: ScreensState | undefined) => screens?.shots_status !== undefined && screens.shots_status !== 'ok'

/** What a card is, first match wins: not needed and approved are settled; then no screenshot (the gate lists a state no shot
 * reached, or the version has no screenshots at all), reopened, else to approve. */
export function cardsOf(screens: ScreensState | undefined, gate: FinishGate | undefined): ScreenCard[] {
  const missing = gate?.missing_shots ?? []
  const noShots = shotsMissing(screens)
  return (screens?.screens ?? []).map((s) => {
    const mine = missing.filter((m) => m.screen === s.screen)
    const by = reopenedBy(s)
    const kind: CardKind = s.status === 'not needed' ? 'not-needed' : s.status === 'approved' ? 'approved'
      : mine.length > 0 || noShots ? 'no-shot' : by ? 'reopened' : 'to-approve'
    const shot = s.states.find((x) => x.reached && x.file) ?? null
    return {
      screen: s.screen, kind, reopenedBy: by, reason: s.reason, openItems: s.open_items, approvedItems: s.approved_items ?? 0,
      file: shot?.file ?? null, version: s.version || screens?.version || '', missing: mine, review: s.review ?? null,
    }
  })
}

/** Cards that can be approved in one go: not yet approved, with a screenshot for every state. */
export const approvable = (c: ScreenCard) => c.kind === 'to-approve' || c.kind === 'reopened'

export function matches(c: ScreenCard, f: CardFilter): boolean {
  switch (f) {
    case 'all': return true
    case 'to-approve': return c.kind === 'to-approve' || c.kind === 'reopened' || c.kind === 'no-shot'
    case 'reopened': return c.reopenedBy !== null
    case 'no-shot': return c.kind === 'no-shot'
    case 'not-needed': return c.kind === 'not-needed'
  }
}

export function filterCounts(cards: ScreenCard[]): Record<CardFilter, number> {
  const out: Record<CardFilter, number> = { all: 0, 'to-approve': 0, reopened: 0, 'no-shot': 0, 'not-needed': 0 }
  for (const f of Object.keys(out) as CardFilter[]) out[f] = cards.filter((c) => matches(c, f)).length
  return out
}

/**
 * The screens to approve: the approvable cards whose tick is on. A tick is on unless it was turned off, except for a screen
 * with open changes: approving it drops or carries them, so it starts unticked and is in only when `on` holds it. A screen
 * with approved changes that are not applied yet is never in: they are work to do, so Apply comes first (#1413).
 */
export function toApprove(cards: ScreenCard[], off: ReadonlySet<string>, on: ReadonlySet<string> = new Set()): string[] {
  return cards.filter((c) => approvable(c) && c.approvedItems === 0 && (c.openItems > 0 ? on.has(c.screen) : !off.has(c.screen))).map((c) => c.screen)
}

/** How many approved changes wait for the next Apply, over all screens. */
export const approvedTotal = (cards: ScreenCard[]) => cards.reduce((n, c) => n + c.approvedItems, 0)

/** Whether a pin is about this screen (case and spacing aside, like the server's screen_key). */
export const sameScreen = (a: string, b: string) => a.toLowerCase().split(/\s+/).filter(Boolean).join(' ') === b.toLowerCase().split(/\s+/).filter(Boolean).join(' ')

/** How far an Approve all got: `message` is the server's reason for the screen it stopped at. */
export interface ApproveProgress { done: number; total: number; failed: string | null; message: string }

/**
 * The red line that stays after an approval failed: "Approved 0 of 6. Experiment list has no screenshots yet: …". The server's
 * message is the reason; the screen is named in front of it when the message does not name it.
 */
export function failLine(p: ApproveProgress): string {
  if (p.failed === null) return ''
  const head = `Approved ${p.done} of ${p.total}.`
  const msg = p.message.trim().replace(/[.\s]+$/, '')
  if (msg === '') return `${head} “${p.failed}” failed: fix it, then approve the rest.`
  return `${head} ${msg.toLowerCase().includes(p.failed.toLowerCase()) ? '' : `“${p.failed}”: `}${msg}.`
}

const settled = (s: ScreenStatus) => s.status === 'approved' || s.status === 'not needed'

/**
 * How many states have no screenshot. With screenshots the gate knows (it lists the states no shot reached); without any, the
 * gate lists nothing, so every state of a screen still to approve counts, overrides aside.
 */
export function statesWithoutShot(screens: ScreensState | undefined, gate: FinishGate | undefined): number {
  if (!shotsMissing(screens)) return gate?.missing_shots?.length ?? 0
  return (screens?.screens ?? []).filter((s) => !settled(s)).reduce((n, s) => n + s.states.filter((x) => !x.reached && !x.override).length, 0)
}

export interface ApproveNotice {
  /** no review of the option has ended: advise running it first */
  unreviewed: boolean
  reviewRunning: boolean
  /** why the newest review of the newest version failed ("" when it did not) */
  reviewError: string
  shots: 'ok' | 'taking' | 'missing'
  /** what is wrong with the screenshots ('missing' only) */
  shotsReason: string
  /** why Approve all is off for these reasons, or null */
  offReason: string | null
}

/** What the Approve step says before the cards, and why Approve all is off, from the screens list. Null: nothing to say
 * (the option was reviewed and its screenshots are there, or every screen is settled). */
export function approveNotice(screens: ScreensState | undefined): ApproveNotice | null {
  if (!screens || screens.screens.length === 0 || screens.screens.every(settled)) return null
  const status = screens.shots_status
  const shots = status === undefined || status === 'ok' ? 'ok' : status === 'running' ? 'taking' : 'missing'
  const unreviewed = screens.reviewed === false
  const reviewRunning = screens.review_running === true
  const reviewError = screens.review_error ?? ''
  const error = (screens.shots_error ?? '').trim()
  const shotsReason = shots !== 'missing' ? ''
    : status === 'unavailable' ? `The screenshots are not available${error ? `: ${error}` : '.'}`
    : status === 'failed' ? `Taking the screenshots failed${error ? `: ${error}` : '.'}`
    : 'There are no screenshots yet.'
  if (reviewRunning) {
    return { unreviewed, reviewRunning, reviewError, shots, shotsReason, offReason: 'The review is running. Approve all turns on when it ends.' }
  }
  if (!unreviewed && shots === 'ok') return null
  const offReason = shots === 'taking' ? 'Taking the screenshots. Approve all turns on when they are there.'
    : shots === 'missing' ? 'There are no screenshots to approve from. Run the review or take the screenshots.' : null
  return { unreviewed, reviewRunning, reviewError, shots, shotsReason, offReason }
}

/** Why a button that starts work is off: a job runs, the design is closed, or the budget is used up. */
export function startWhy(editable: boolean, lockedReason: string | null, paused: boolean): string | null {
  if (!editable) return lockedReason
  return paused ? 'The run budget is used up. Raise it to review.' : null
}

/** The open changes that are not on a known screen (#1412): no screen's approval hides them. */
export const unknownScreenPins = (pins: Pin[]): Pin[] => pins.filter((p) => p.screen_unknown === true && (p.status === 'proposed' || p.status === 'approved'))
