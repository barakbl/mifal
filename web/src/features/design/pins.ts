// Pins on a demo: validating what the sandboxed frame says, numbering, grouping and what "Apply changes" would send.
import type { AddPinRequest, FindingSeverity, Pin, PinSource, PinStatus } from '@/lib/api/types'

/** A click the pin script in the demo reports (`source: 'mifal-pin'`, see server seeds/design-kit/pin.js). */
export interface PinClick {
  selector: string; rx: number; ry: number; label: string
  /** inspector mode only: the element's text and its box in the frame's viewport */
  text?: string; box?: FrameBox
}
export interface FrameBox { x: number; y: number; w: number; h: number; vw: number; vh: number }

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
  const click: PinClick = { selector: d.selector, rx: d.rx, ry: d.ry, label }
  if (typeof d.text === 'string') click.text = d.text.slice(0, TEXT_MAX)
  const box = parseBox(d.box)
  if (box) click.box = box
  return click
}

const TEXT_MAX = 200
const finite = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

/** The element's box as the (untrusted) frame reports it: finite numbers, sizes and viewport positive, and kept sane. */
function parseBox(v: unknown): FrameBox | null {
  if (typeof v !== 'object' || v === null) return null
  const b = v as Record<string, unknown>
  if (!finite(b.x) || !finite(b.y) || !finite(b.w) || !finite(b.h) || !finite(b.vw) || !finite(b.vh)) return null
  if (b.vw <= 0 || b.vh <= 0 || b.w < 0 || b.h < 0) return null
  const cap = (n: number) => Math.min(100_000, Math.max(-100_000, n))
  return { x: cap(b.x), y: cap(b.y), w: cap(b.w), h: cap(b.h), vw: cap(b.vw), vh: cap(b.vh) }
}

/** Mirrors the server's selector subset (design_selector.py): `tag#id.class:nth-of-type(n)` parts joined by ` > `. */
const PART_RE = /^(?:[a-z][a-z0-9-]*)?(?:#[A-Za-z][\w-]*)?(?:\.[A-Za-z_][\w-]*)*(?::nth-of-type\([1-9][0-9]{0,3}\))?$/

/** Whether `message` was posted by the demo frame itself (and not by another window). */
export function isFromFrame(source: MessageEventSource | null, frame: HTMLIFrameElement | null): boolean {
  return frame !== null && frame.contentWindow !== null && source === frame.contentWindow
}

/** The pins the frame draws: changes still to do or decide (approved or proposed) that point at a spot (chat suggestions
 * too, when they carry a selector), not finished ones; numbered like the side panel (position in the list, from 1).
 * `status` lets the frame style a marker (the frame also dims one that is resolved, applied or lost). */
export function framePins(pins: Pin[]): { id: string; n: number; selector: string; rx: number; ry: number; status: PinStatus }[] {
  return pins.flatMap((p, i) => ((p.status === 'approved' || p.status === 'proposed') && p.selector ? [{ id: p.id, n: i + 1, selector: p.selector, rx: p.rx, ry: p.ry, status: p.status }] : []))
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
export const SOURCE_LABEL: Record<PinSource, string> = { you: 'You', chat: 'Chat', ui: 'UI review', ux: 'UX review', brief: 'Brief', tester: 'Tester' }

const OWN_SOURCES: PinSource[] = ['you', 'chat', 'brief', 'tester']

/** The order of the list of changes an approval drops: the owner's own first, then the reviewers'; approved before proposed. */
export function dropOrder(pins: Pin[]): Pin[] {
  const rank = (p: Pin) => (OWN_SOURCES.includes(p.source) ? 0 : 2) + (p.status === 'approved' ? 0 : 1)
  return pins.map((p, i) => ({ p, i })).sort((a, b) => rank(a.p) - rank(b.p) || a.i - b.i).map((x) => x.p)
}

/** Findings by severity, most severe first; one without a severity counts as `should_fix`. */
export function groupFindings(findings: Pin[]): { severity: FindingSeverity; items: Pin[] }[] {
  return SEVERITY_ORDER.map((severity) => ({
    severity, items: findings.filter((f) => (f.severity ?? 'should_fix') === severity),
  })).filter((g) => g.items.length > 0)
}

/** The dismissal reason must be one non-empty line (the server writes it into the brief as one bullet). */
export const validReason = (reason: string): boolean => reason.trim().length > 0 && !reason.trim().includes('\n') && reason.length <= 200

/** Why a review did nothing: it only looks at a version that is new. */
export const NOTHING_CHANGED = 'Nothing changed since the last review. Apply the approved changes to make a new version.'

/** The round's counts: "Round 3: 2 new, 1 repeat (bumped), 0 dropped as decided". No running total. */
export function roundLine(review: {
  id: string; status: string; findings?: number; bumped?: number; dropped?: number; reopened?: number
  nothing_changed?: boolean; previous?: string | null; skipped_nice?: number; no_shot?: number
}): string | null {
  if (review.status !== 'done') return null
  if (review.nothing_changed) return NOTHING_CHANGED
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
  // the same rule as the server (design_shots.slug): a trailing `( ... )` explanation is not part of the name, 40 characters at most
  const slug = (t: string) => (t.replace(/\s*\([^()]*\)\s*$/, '').trim() || t).toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)
  if (!screen) return ''
  return `#screen=${slug(screen)}${state ? `&state=${slug(state)}` : ''}`
}

export type ChangeFilters = { source: PinSource | 'all'; severity: FindingSeverity | 'all'; screen: string; status: PinStatus | 'open' | 'all' }
export const NO_FILTERS: ChangeFilters = { source: 'all', severity: 'all', screen: 'all', status: 'all' }

/** The list under the filters: by source, severity, screen and status. */
export function filterChanges(pins: Pin[], f: ChangeFilters): Pin[] {
  return pins.filter((p) =>
    (f.source === 'all' || p.source === f.source) && (f.severity === 'all' || (p.severity ?? 'should_fix') === f.severity)
    && (f.screen === 'all' || (p.screen ?? '') === f.screen) && (f.status === 'all' || (f.status === 'open' ? p.status === 'proposed' || p.status === 'approved' : p.status === f.status)))
}

// -- the focus view's URL (docs/design-studio.md, "Focus view") ----------------------------------------------------

export type FocusView = 'phone' | 'iphone-closed' | 'iphone-open' | 'desktop'
/** The size a change or a chat question is made at: the shot viewport names, plus the iPhone closed (no shots, no checks). */
export type PinViewport = '360' | 'iphone-closed' | 'iphone-open' | 'desktop'
/**
 * The four sizes of the focus view (#1377), in the order of the toolbar. `phone` and `desktop` fill the area (the phone's
 * frame is 360 px wide, the desktop's is 1280 px wide and scaled down on a phone); the iPhone sizes are a fixed frame
 * (iPhone Duo: closed 466 x 678, open 951 x 669) that is centred and scaled down to fit both width and height. The frame
 * is sized only: the viewer's own pointer decides what `pointer: coarse` does.
 */
export const FOCUS_VIEWS: { view: FocusView; viewport: PinViewport; label: string; width: number; height: number | null }[] = [
  { view: 'phone', viewport: '360', label: 'Phone', width: 360, height: null },
  { view: 'iphone-closed', viewport: 'iphone-closed', label: 'iPhone closed', width: 466, height: 678 },
  { view: 'iphone-open', viewport: 'iphone-open', label: 'iPhone open', width: 951, height: 669 },
  { view: 'desktop', viewport: 'desktop', label: 'Desktop', width: 1280, height: null },
]
/** The iPhone sizes by name ("iPhone open"); `other` is what the list showed before for the two older sizes ("360", "phone"). */
export const viewportLabel = (viewport: string | undefined, other: string): string =>
  FOCUS_VIEWS.find((v) => v.viewport === viewport && v.view.startsWith('iphone'))?.label ?? other

export type FocusTheme = 'light' | 'dark'
export interface FocusParams { option: string; version: string; view: FocusView; theme: FocusTheme; screen: string; state: string }
export const FOCUS_DEFAULTS: FocusParams = { option: '', version: '', view: 'phone', theme: 'light', screen: '', state: '' }

/** The shot viewport a focus view corresponds to. */
export const viewportOf = (view: FocusView): PinViewport => FOCUS_VIEWS.find((v) => v.view === view)?.viewport ?? 'desktop'

/** The focus view's state from its query string; an unknown value falls back to its default. */
export function parseFocusSearch(search: URLSearchParams): FocusParams {
  const get = (k: string) => search.get(k) ?? ''
  const option = /^[a-z]$/.test(get('option')) ? get('option') : ''
  const version = /^v[1-9][0-9]{0,3}$/.test(get('version')) ? get('version') : ''
  return {
    option, version, view: FOCUS_VIEWS.find((v) => v.view === get('view'))?.view ?? 'phone', theme: get('theme') === 'dark' ? 'dark' : 'light',
    screen: get('screen').slice(0, 200), state: get('state').slice(0, 200),
  }
}

/** The query string of a focus view (defaults are left out, so a short link stays short). */
export function focusSearch(p: Partial<FocusParams>): string {
  const q = new URLSearchParams()
  if (p.option) q.set('option', p.option)
  if (p.version) q.set('version', p.version)
  if (p.view && p.view !== FOCUS_DEFAULTS.view) q.set('view', p.view)
  if (p.theme && p.theme !== FOCUS_DEFAULTS.theme) q.set('theme', p.theme)
  if (p.screen) q.set('screen', p.screen)
  if (p.state) q.set('state', p.state)
  const text = q.toString()
  return text ? `?${text}` : ''
}

export interface ScreenState { screen: string; state: string }

/** The screen names of a brief, once each: the choices for a change that is not on a known screen (#1412). */
export const screenNames = (states: ScreenState[]): string[] => [...new Set(states.map((x) => x.screen))]

/** Every screen × state of the brief (`## Screens`: a bullet per screen, indented bullets are its states); mirrors design_brief.py. */
export function briefScreenStates(markdown: string): ScreenState[] {
  const m = /^##[ \t]+Screens[ \t]*$/im.exec(markdown)
  if (!m) return []
  const rest = markdown.slice(m.index + m[0].length)
  const next = /^##[ \t]+\S/m.exec(rest)
  const lines = (next ? rest.slice(0, next.index) : rest).split('\n')
  const screens: { name: string; states: string[] }[] = []
  for (const line of lines) {
    const b = /^(\s*)[-*]\s+(.+?)\s*$/.exec(line)
    if (!b) continue
    if (b[1] && screens.length > 0) { screens[screens.length - 1].states.push(b[2]); continue }
    const name = (/^\*\*(.+?)\*\*/.exec(b[2])?.[1] ?? b[2]).replace(/:$/, '').trim()
    if (name && name.toLowerCase() !== '(none)') screens.push({ name: name.slice(0, 200), states: [] })
  }
  return screens.slice(0, 30).flatMap((s) => (s.states.length > 0 ? s.states : ['']).map((state) => ({ screen: s.name, state })))
}

/** Whether the screenshots say the demo did not reach this screen and state from its link. */
export function isUnreached(unreached: { screen: string; state: string }[] | undefined, at: ScreenState): boolean {
  return (unreached ?? []).some((u) => u.screen === at.screen && (u.state ?? '') === at.state)
}

/** Where the inspector box sits: just under the element in the page, kept inside the page (the frame is scaled and offset). */
export function boxAnchor(
  box: FrameBox, frame: { left: number; top: number; width: number; height: number }, page: { width: number; height: number }, size: { width: number; height: number },
): { left: number; top: number } {
  const sx = frame.width / box.vw
  const sy = frame.height / box.vh
  const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v))
  const left = frame.left + box.x * sx
  const below = frame.top + (box.y + box.h) * sy + 8
  const above = frame.top + box.y * sy - size.height - 8
  const top = below + size.height <= page.height ? below : above >= 0 ? above : clamp(below, 0, page.height - size.height)
  return { left: clamp(left, 8, Math.max(8, page.width - size.width - 8)), top: Math.max(0, top) }
}

/** The approved changes that ask the designer to make the unreached states open from their link: one per screen. `names` are
 * "screen · state" (or just "screen"); a screen with several unreached states gets one change that lists them all. */
export function unreachedChanges(names: string[]): AddPinRequest[] {
  const byScreen = new Map<string, string[]>()
  for (const n of names) {
    const [screen, ...rest] = n.split(' · ')
    byScreen.set(screen, [...(byScreen.get(screen) ?? []), rest.join(' · ')])
  }
  if (byScreen.size === 0) {
    return [{
      selector: 'body', rx: 0.5, ry: 0.5, viewport: 'desktop',
      text: 'Make every screen and state of the brief open from the URL hash, as #screen=<slug>&state=<slug> (slugs are the lower-case, dash-separated names in the brief), and keep the state switcher marked data-mifal-scaffold.',
    }]
  }
  return [...byScreen].map(([screen, all]) => {
    const states = all.filter(Boolean)
    const slug = (v: string) => v.toLowerCase().replace(/\([^()]*\)\s*$/, '').trim().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)
    const link = (st: string) => `#screen=${slug(screen)}${st ? `&state=${slug(st)}` : ''}`
    const links = states.length > 0 ? states.map(link) : [link('')]
    return {
      selector: 'body', rx: 0.5, ry: 0.5, screen, ...(states.length === 1 ? { state: states[0] } : {}), viewport: 'desktop' as const,
      text: `Make ${states.length > 0 ? `the state${states.length === 1 ? '' : 's'} ${states.join(', ')} of "${screen}"` : `the screen "${screen}"`} open from the URL hash: ${links.join(', ')} `
        + '(the slugs are the exact values of data-screen and data-state). Keep the state switcher marked data-mifal-scaffold. The screenshots could not reach it from its link.',
    }
  })
}
