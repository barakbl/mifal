// Pins on a demo: validating what the sandboxed frame says, numbering, grouping and what "Apply changes" would send.
import type { FindingSeverity, Pin, PinSource, PinStatus } from '@/lib/api/types'

/** A click the pin script in the demo reports (`source: 'mifal-pin'`, see server seeds/design-kit/pin.js). */
export interface PinClick { selector: string; rx: number; ry: number; label: string }

const SELECTOR_MAX = 300
const LABEL_MAX = 80

const isFraction = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 1

/**
 * The pin click in a message from the demo frame, or null. The demo is untrusted, so the shape is checked strictly:
 * a wrong source, type or field, a selector that is not in the tiny subset the pin script writes, or a position
 * outside the element are all dropped.
 */
export function parsePinMessage(data: unknown): PinClick | null {
  if (typeof data !== 'object' || data === null) return null
  const d = data as Record<string, unknown>
  if (d.source !== 'mifal-pin' || d.type !== 'pin') return null
  if (typeof d.selector !== 'string' || d.selector.length === 0 || d.selector.length > SELECTOR_MAX) return null
  if (!d.selector.split(' > ').every((part) => PART_RE.test(part))) return null
  if (!isFraction(d.rx) || !isFraction(d.ry)) return null
  const label = typeof d.label === 'string' ? d.label.slice(0, LABEL_MAX) : ''
  return { selector: d.selector, rx: d.rx, ry: d.ry, label }
}

/** Mirrors the server's selector subset (design_selector.py): `tag#id.class:nth-of-type(n)` parts joined by ` > `. */
const PART_RE = /^(?:[a-z][a-z0-9-]*)?(?:#[A-Za-z][\w-]*)?(?:\.[A-Za-z_][\w-]*)*(?::nth-of-type\([1-9][0-9]{0,3}\))?$/

/** Whether `message` was posted by the demo frame itself (and not by another window). */
export function isFromFrame(source: MessageEventSource | null, frame: HTMLIFrameElement | null): boolean {
  return frame !== null && frame.contentWindow !== null && source === frame.contentWindow
}

/** The pins the frame draws: changes still to do or decide (approved or proposed) that point at a spot, not chat
 * suggestions or finished ones; numbered like the side panel (position in the list, from 1). */
export function framePins(pins: Pin[]): { id: string; n: number; selector: string; rx: number; ry: number }[] {
  return pins.flatMap((p, i) => ((p.status === 'approved' || p.status === 'proposed') && p.source !== 'chat' ? [{ id: p.id, n: i + 1, selector: p.selector, rx: p.rx, ry: p.ry }] : []))
}

/** What "Apply changes" would send: the approved changes (nothing else). */
export function applyPreview(pins: Pin[]): number {
  return pins.filter((p) => p.status === 'approved').length
}

/** "Apply changes (2 approved)" */
export function applyLabel(approved: number, briefChanged: boolean): string {
  const parts = [approved > 0 ? `${approved} approved` : '', briefChanged ? 'brief edit' : ''].filter(Boolean)
  return parts.length ? `Apply changes (${parts.join(', ')})` : 'Apply changes'
}

export const STATUS_LABEL: Record<PinStatus, string> = {
  proposed: 'To decide', approved: 'Approved', applied: 'Applied', rejected: 'Rejected', carried: 'Carried to dev',
}

export const SEVERITY_LABEL: Record<FindingSeverity, string> = { blocking: 'Blocking', should_fix: 'Should fix', nice_to_have: 'Nice to have' }
export const SEVERITY_ORDER: FindingSeverity[] = ['blocking', 'should_fix', 'nice_to_have']
export const SOURCE_LABEL: Record<PinSource, string> = { you: 'You', chat: 'Chat', ui: 'UI review', ux: 'UX review', brief: 'Brief' }

/** Findings by severity, most severe first; one without a severity counts as `should_fix`. */
export function groupFindings(findings: Pin[]): { severity: FindingSeverity; items: Pin[] }[] {
  return SEVERITY_ORDER.map((severity) => ({
    severity, items: findings.filter((f) => (f.severity ?? 'should_fix') === severity),
  })).filter((g) => g.items.length > 0)
}

/** The dismissal reason must be one non-empty line (the server writes it into the brief as one bullet). */
export const validReason = (reason: string): boolean => reason.trim().length > 0 && !reason.trim().includes('\n') && reason.length <= 200

/** The round's counts: "Round 3: 2 new, 1 repeat (bumped), 0 dropped as decided". No running total. */
export function roundLine(review: {
  id: string; status: string; findings?: number; bumped?: number; dropped?: number; reopened?: number
  nothing_changed?: boolean; previous?: string | null; skipped_nice?: number; no_shot?: number
}): string | null {
  if (review.status !== 'done') return null
  if (review.nothing_changed) return `Nothing changed since ${review.previous ?? 'the last review'}: no review was needed`
  const fresh = review.findings ?? 0
  const bumped = review.bumped ?? 0
  const dropped = review.dropped ?? 0
  const reopened = review.reopened ?? 0
  const round = `Round ${review.id.replace(/^r/, '')}`
  const nice = review.skipped_nice ?? 0
  const noShot = review.no_shot ?? 0
  return `${round}: ${fresh} new, ${bumped} ${bumped === 1 ? 'repeat' : 'repeats'} (bumped), ${dropped} dropped as decided` + (reopened > 0 ? `, ${reopened} reopened` : '')
    + (nice > 0 ? `, ${nice} nice-to-have${nice === 1 ? '' : 's'} left out` : '') + (noShot > 0 ? `, ${noShot} named no screenshot (dropped)` : '')
}

/** The demo's own link to a screen and state (`#screen=<slug>&state=<slug>`: the lower-case, dash-separated names). */
export function demoHash(screen?: string, state?: string): string {
  const slug = (t: string) => t.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
  if (!screen) return ''
  return `#screen=${slug(screen)}${state ? `&state=${slug(state)}` : ''}`
}

export type ChangeFilters = { source: PinSource | 'all'; severity: FindingSeverity | 'all'; screen: string; status: PinStatus | 'all' }
export const NO_FILTERS: ChangeFilters = { source: 'all', severity: 'all', screen: 'all', status: 'all' }

/** The list under the filters: by source, severity, screen and status. */
export function filterChanges(pins: Pin[], f: ChangeFilters): Pin[] {
  return pins.filter((p) =>
    (f.source === 'all' || p.source === f.source) && (f.severity === 'all' || (p.severity ?? 'should_fix') === f.severity)
    && (f.screen === 'all' || (p.screen ?? '') === f.screen) && (f.status === 'all' || p.status === f.status))
}
