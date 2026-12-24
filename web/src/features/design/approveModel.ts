// The Approve step's grid: one card per screen, built from the screens list and the finish gate (pure, no fetching).
import type { FinishGate, ReviewBadgeName, ScreenStatus, ScreensState } from '@/lib/api/types'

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

/** What a card is, first match wins: not needed and approved are settled; then no screenshot, reopened, else to approve. */
export function cardsOf(screens: ScreensState | undefined, gate: FinishGate | undefined): ScreenCard[] {
  const missing = gate?.missing_shots ?? []
  return (screens?.screens ?? []).map((s) => {
    const mine = missing.filter((m) => m.screen === s.screen)
    const by = reopenedBy(s)
    const kind: CardKind = s.status === 'not needed' ? 'not-needed' : s.status === 'approved' ? 'approved'
      : mine.length > 0 ? 'no-shot' : by ? 'reopened' : 'to-approve'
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
