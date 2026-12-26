// The phone audit's rules (docs/phone-audit.md). `measure*` run inside the page (page.evaluate: self-contained, no
// imports); the rest is plain logic (the allowlist, the ratchet, report shapes) that vitest covers.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))

/**
 * The sizes. `engine` is the browser that runs them: the iPhone sizes run in WebKit (Safari's engine), the others in
 * Chromium. `iphone` sizes also get the layout rules (off-center, overlap, popup-outside, safe-area). `mobile` sets the
 * emulation's `isMobile` (meta viewport, touch events): 768 px stays a tablet in desktop mode, as before.
 */
export const SIZES = [
  { name: '360', width: 360, height: 780, touch: true, mobile: true, engine: 'chromium', iphone: false },
  { name: '390', width: 390, height: 844, touch: true, mobile: true, engine: 'chromium', iphone: false }, // iPhone 13
  { name: '768', width: 768, height: 1024, touch: true, mobile: false, engine: 'chromium', iphone: false }, // tablet portrait, touch: 768 px is `md`, so the tab bar is gone and the desktop header shows, but a touch tablet has a coarse pointer, so the 44 px rule applies
  // iPhone Duo (a foldable iPhone, measured on real screenshots at 3x, #1375): closed, open (wider than `md`, so the desktop header comes with touch sizes) and open turned
  { name: 'iphone-closed', width: 466, height: 678, touch: true, mobile: true, engine: 'webkit', iphone: true },
  { name: 'iphone-open', width: 951, height: 669, touch: true, mobile: true, engine: 'webkit', iphone: true },
  { name: 'iphone-open-portrait', width: 669, height: 951, touch: true, mobile: true, engine: 'webkit', iphone: true },
] as const
export const THEMES = ['light', 'dark'] as const
export type SizeName = (typeof SIZES)[number]['name']
export type Theme = (typeof THEMES)[number]
export type Rule = 'sideways-scroll' | 'touch-target' | 'clipped-text' | 'tab-bar' | 'console-error' | 'load' | 'off-center' | 'overlap' | 'popup-outside' | 'popup-off-center' | 'open-failed' | 'safe-area'
export const RULES: Rule[] = ['sideways-scroll', 'touch-target', 'clipped-text', 'tab-bar', 'console-error', 'load', 'off-center', 'overlap', 'popup-outside', 'popup-off-center', 'open-failed', 'safe-area']

/** What the `safe-area` rule sets on <html>: Playwright's WebKit reports 0 for env(safe-area-inset-*), the real phone does not. */
export const SAFE_AREA = { top: 20, right: 75, bottom: 34, left: 0 } as const

// The layout rules (off-center, overlap, popup-outside, popup-off-center, safe-area), their selectors and the iPhone sizes live in the
// Python package, because Design Studio runs the same rules in its own browser (#1377): server/src/mifal/layout_rules/.
import { CENTRED_POPUP_SELECTOR, CONTROL_SELECTOR, LAYOUT_ALLOW, POPUP_SELECTOR as MENU_POPUP_SELECTOR, measureLayout, measurePopups } from '../../server/src/mifal/layout_rules/rules.mjs'
export { CENTRED_POPUP_SELECTOR, CONTROL_SELECTOR, measureLayout, measurePopups }

/** Selector of open popups (menus, selects, popovers, tooltips, dialogs, sheets, drawers) for the `popup-outside` rule. */
export const POPUP_SELECTOR = `${MENU_POPUP_SELECTOR}, [data-slot="dialog-content"], [data-slot="alert-dialog-content"], [role="dialog"], [role="alertdialog"]`

/** What the "open things" pass waits for when a page's `opens` entry names none: a dialog, sheet, drawer, menu or list that opened. */
export const OPEN_ROOT = '[role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"]'

export interface Violation { rule: Rule; detail: string }
export interface Result { route: string; url: string; area: string; size: SizeName; theme: Theme; violations: Violation[]; screenshot: string; /** the shots of what the page's buttons opened (dialogs, sheets, menus), by label */ opens?: { label: string; screenshot: string }[] }

/** Console messages that are not a defect of the page (an aborted stream when the page navigates away). */
export const CONSOLE_IGNORE: { pattern: RegExp; reason: string }[] = [
  { pattern: /ERR_ABORTED|net::ERR_FAILED.*events/i, reason: 'an SSE stream cut off when the page closes' },
  { pattern: /Failed to load resource: the server responded with a status of 40[134]/i, reason: 'a deliberate 401/403/404 (the no-such-page route, an unconfigured toggle service)' },
]

/** Controls under 44 px that are fine on purpose. One line of reason each; a new entry needs a reviewer's yes. */
export const TARGET_ALLOW: { selector: string; reason: string }[] = [
  { selector: '.react-flow__handle', reason: 'canvas connection handles: the editor is not a phone page (it asks for a bigger screen)' },
  { selector: '.react-flow__controls-button', reason: 'canvas zoom buttons of the editor' },
  { selector: '[data-phone-audit="skip"]', reason: 'an element a page marks as decorative or a duplicate of a larger target' },
  { selector: LAYOUT_ALLOW, reason: 'a native control inside a label that is 44 px tall (the label is the target)' },
]

export interface Measured { rule: Rule; detail: string; key: string }

/**
 * Runs in the page: sideways scroll of the document, naming the widest elements. A page can also hide its overflow
 * (an ancestor with `overflow: hidden` cuts the content at the screen edge): those elements are named too, unless they
 * sit in a scroller on purpose (`overflow-x: auto | scroll`, or the pannable canvas of the editor) or are parked off screen (closed sheets, `inert`, hidden).
 */
export function measureSideways(): Measured[] {
  const doc = document.documentElement
  const vw = doc.clientWidth
  const describe = (el: Element) => {
    const tid = el.getAttribute('data-testid')
    return el.tagName.toLowerCase() + (tid ? `[data-testid=${tid}]` : '') + (el.id ? `#${el.id}` : '')
  }
  const out: Measured[] = []
  if (doc.scrollWidth > vw) {
    const wide = [...document.body.querySelectorAll('*')]
      .map((el) => ({ el, right: el.getBoundingClientRect().right, width: el.getBoundingClientRect().width }))
      .filter((x) => x.right > vw + 1 && x.width > 0)
      .sort((a, b) => b.right - a.right)
      .slice(0, 5)
    out.push({ rule: 'sideways-scroll', key: 'page', detail: `scrollWidth ${doc.scrollWidth} > clientWidth ${vw}; widest: ${wide.map((x) => `${describe(x.el)} (${Math.round(x.width)} px wide, ends at ${Math.round(x.right)})`).join(', ') || 'none found'}` })
    return out
  }
  const offending = new Set<Element>()
  for (const el of document.body.querySelectorAll<HTMLElement>('*')) {
    const r = el.getBoundingClientRect()
    if (r.width === 0 || r.height === 0 || r.right <= vw + 1) continue
    if (el.closest('[inert], [aria-hidden="true"], [hidden], [data-state="closed"], .sr-only, [data-phone-audit="skip"]')) continue
    const cs = getComputedStyle(el)
    if (cs.visibility === 'hidden' || cs.display === 'none' || cs.position === 'fixed' || cs.position === 'sticky') continue
    let scroller = false
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const ps = getComputedStyle(p)
      if (ps.overflowX === 'auto' || ps.overflowX === 'scroll') { scroller = true; break }
      // the canvas of the editor pans and zooms: what lies outside the screen is reached by dragging, not cut off
      if (p.classList.contains('react-flow__viewport')) { scroller = true; break }
      if (ps.position === 'fixed') { scroller = true; break }
    }
    if (!scroller && (el.textContent ?? '').trim()) offending.add(el)
  }
  const tops = [...offending].filter((el) => !el.parentElement || !offending.has(el.parentElement))
  tops.sort((a, b) => b.getBoundingClientRect().right - a.getBoundingClientRect().right)
  if (tops.length > 0) {
    out.push({ rule: 'sideways-scroll', key: 'clipped-overflow', detail: `content wider than the screen (${vw} px), cut off by an overflow: hidden ancestor: ${tops.slice(0, 5).map((el) => `${describe(el)} (${Math.round(el.getBoundingClientRect().width)} px wide, ends at ${Math.round(el.getBoundingClientRect().right)})`).join(', ')}` })
  }
  return out
}

/** Runs in the page: visible controls under 44 x 44 px. `allow` = TARGET_ALLOW selectors; a scope limits it to the controls inside an open popup. */
export function measureTargets(arg: string[] | readonly [string[], string | null]): Measured[] {
  // a list of allowed selectors, or [allowed selectors, a scope]: with a scope only the controls inside it count (an open dialog)
  const [allow, scope] = Array.isArray(arg[0]) ? (arg as readonly [string[], string | null]) : [arg as string[], null]
  const sel = 'a[href], button, input:not([type="hidden"]), select, textarea, [role="button"], [role="tab"], [role="switch"], [role="menuitem"], [role="checkbox"], [data-hint]'
  const out: Measured[] = []
  const seen = new Set<string>()
  for (const el of document.querySelectorAll<HTMLElement>(sel)) {
    if (scope && !el.closest(scope)) continue
    if (allow.some((a) => el.matches(a) || el.closest(a))) continue
    // a control inside another control (a hint span in a tab-bar link) is part of that target, which is measured itself
    if (el.parentElement?.closest(sel)) continue
    const cs = getComputedStyle(el)
    if (cs.visibility === 'hidden' || cs.display === 'none' || cs.pointerEvents === 'none') continue
    if ((el as HTMLButtonElement).disabled) continue
    const r = el.getBoundingClientRect()
    if (r.width === 0 || r.height === 0) continue
    // inside a clipped scroller and out of view: not tappable now
    if (r.bottom < 0 || r.right < 0) continue
    // a link inside running text is covered by the touch-target ticket (#732); only block-level controls are measured here
    // an invisible hit area (touch-target-inline, a Hint on plain text) is an absolute ::after centred on the element
    let w = r.width
    let h = r.height
    const after = getComputedStyle(el, '::after')
    if (after.content !== 'none' && after.position === 'absolute') {
      w = Math.max(w, parseFloat(after.width) || 0, parseFloat(after.minWidth) || 0)
      h = Math.max(h, parseFloat(after.height) || 0, parseFloat(after.minHeight) || 0)
    }
    if (w >= 44 && h >= 44) continue
    const label = (el.getAttribute('aria-label') || el.textContent || el.getAttribute('title') || '').trim().replace(/\s+/g, ' ').slice(0, 30)
    const tid = el.getAttribute('data-testid')
    const name = `${el.tagName.toLowerCase()}${tid ? `[data-testid=${tid}]` : ''} "${label}"`
    const key = `${el.tagName.toLowerCase()}${tid ? `:${tid}` : ''}:${label}`
    if (seen.has(key)) continue
    seen.add(key)
    out.push({ rule: 'touch-target', key, detail: `${name} is ${Math.round(r.width)} x ${Math.round(r.height)} px` })
  }
  // a long list (the logs page) names the first 25 and counts the rest
  if (out.length > 25) { const more = out.length - 25; out.length = 25; out.push({ rule: 'touch-target', key: 'more', detail: `… and ${more} more controls under 44 x 44 px` }) }
  return out
}

/** Runs in the page: text cut by `overflow: hidden` with no ellipsis and no way to see the rest. */
export function measureClipped(scope?: string | null): Measured[] {
  // whether the visible text of a control lies outside the control's own box. `scrollWidth` alone also counts an absolute hit area
  // (touch-target-inline), a screen-reader span and a child cut by its own box, none of which is a label that spills out; the rects of the
  // real text nodes are measured instead. (Inside the function: Playwright serialises this function alone.)
  function labelSpills(el: HTMLElement): boolean {
    const box = el.getBoundingClientRect()
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!(n.textContent ?? '').trim()) continue
      let hidden = false
      for (let p: HTMLElement | null = n.parentElement; p && p !== el.parentElement; p = p.parentElement) {
        const cs = getComputedStyle(p)
        if (cs.position === 'absolute' || cs.position === 'fixed' || cs.display === 'none' || cs.visibility === 'hidden' || cs.overflowX === 'hidden' || cs.overflowX === 'clip' || (p !== el && cs.display !== 'inline' && (p.clientWidth <= 1 || p.clientHeight <= 1))) { hidden = true; break }
      }
      if (hidden) continue
      const range = document.createRange()
      range.selectNodeContents(n)
      const r = range.getBoundingClientRect()
      if (r.width === 0) continue
      if (r.right > box.right + 1 || r.left < box.left - 1) {
      // cut by a box further out (an ellipsis line, a scroller): that box's own rule judges it, not this control
      let cut = false
      for (let a: HTMLElement | null = el.parentElement; a && a !== document.body; a = a.parentElement) {
        const acs = getComputedStyle(a)
        if (acs.overflowX === 'hidden' || acs.overflowX === 'clip' || acs.overflowX === 'auto' || acs.overflowX === 'scroll') {
          const ab = a.getBoundingClientRect()
          if (r.right > ab.right + 1 || r.left < ab.left - 1) { cut = true; break }
        }
      }
      if (!cut) return true
    }
    }
    return false
  }
  const out: Measured[] = []
  const seen = new Set<string>()
  for (const el of document.body.querySelectorAll<HTMLElement>('*')) {
    if (scope && !el.closest(scope)) continue
    const cs = getComputedStyle(el)
    if (cs.display === 'none' || cs.visibility === 'hidden') continue
    const hiddenX = cs.overflowX === 'hidden' || cs.overflowX === 'clip'
    const hiddenY = cs.overflowY === 'hidden' || cs.overflowY === 'clip'
    // a button or link whose label is wider than the button (a flex item squeezed under its text): the text spills out of the control or is cut by it
    if (!hiddenX && !hiddenY && el.matches('button, a[href], [role="button"], [role="tab"]') && cs.textOverflow !== 'ellipsis' && el.clientWidth > 1 && el.scrollWidth > el.clientWidth + 1 && (el.textContent ?? '').trim() && !el.closest('[data-phone-audit="skip"]') && labelSpills(el)) {
      const text = (el.textContent ?? '').trim().replace(/\s+/g, ' ').slice(0, 30)
      const key = `${el.tagName.toLowerCase()}:${text}`
      if (!seen.has(key)) {
        seen.add(key)
        out.push({ rule: 'clipped-text', key, detail: `${el.tagName.toLowerCase()} "${text}" is wider than its control (${el.scrollWidth} px of content in ${el.clientWidth} px): the label spills out or is cut` })
      }
      continue
    }
    if (!hiddenX && !hiddenY) continue
    const clipX = hiddenX && el.scrollWidth > el.clientWidth + 1
    const clipY = hiddenY && el.scrollHeight > el.clientHeight + 1
    if (!clipX && !clipY) continue
    if (el.clientWidth <= 1 || el.clientHeight <= 1) continue // visually hidden text (sr-only): not meant to be seen
    if (!(el.textContent ?? '').trim()) continue // an image or a decorative box
    if (cs.textOverflow === 'ellipsis' || cs.webkitLineClamp !== 'none' && cs.webkitLineClamp !== '') continue
    if (el.closest('[title], [data-hint], [aria-expanded], details')) continue
    if (el.matches('[role="dialog"], [data-slot="sheet-content"], [data-slot="dialog-content"], html, body') || el.querySelector('[data-slot], [role="listbox"]') && !el.querySelector(':scope > :not([data-slot])')) continue
    // a flex/grid child that is a scroll container for its own children is fine; look for text nodes cut by this box
    const hasOwnText = [...el.childNodes].some((n) => n.nodeType === 3 && (n.textContent ?? '').trim())
    if (!hasOwnText) continue
    const tid = el.getAttribute('data-testid')
    const text = (el.textContent ?? '').trim().replace(/\s+/g, ' ').slice(0, 30)
    const key = `${el.tagName.toLowerCase()}${tid ? `:${tid}` : ''}:${text}`
    if (seen.has(key)) continue
    seen.add(key)
    out.push({ rule: 'clipped-text', key, detail: `${el.tagName.toLowerCase()}${tid ? `[data-testid=${tid}]` : ''} "${text}" is cut (${el.scrollWidth}x${el.scrollHeight} in ${el.clientWidth}x${el.clientHeight}) with no ellipsis` })
  }
  return out.slice(0, 8)
}

/** Runs in the page: whether the tab bar is shown. */
export function measureTabBar(): { present: boolean; visible: boolean } {
  const el = document.querySelector<HTMLElement>('[data-testid="mobile-tab-bar"]')
  if (!el) return { present: false, visible: false }
  const r = el.getBoundingClientRect()
  const cs = getComputedStyle(el)
  return { present: true, visible: cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0 && r.bottom <= window.innerHeight + 1 }
}

// ---- plain logic (vitest: src/phone-audit-rules.test.ts) ----

/** `column`: a board column that must be in view before the checks and the shot (a phone shows one column at a time; a wide board scrolls) */
export interface RouteVisit { label: string; url: string; expect?: string; column?: string }
/**
 * A dialog, sheet, drawer or menu that a main button of a page opens (the "open things" pass of the audit). The page is
 * loaded again, the `click` selectors are clicked in order (Playwright locators: `[data-testid="x"]`, `text=...`), and `expect`
 * (default: any dialog, sheet, drawer, menu or list) must show. A button that is missing, or a popup that does not appear, is
 * the violation `open-failed`, never a silent skip: give `below` or `from` (a width in px) for a button that exists at some sizes only.
 * The audit only opens; it never submits or changes anything.
 */
export interface RouteOpen { label: string; click: string[]; expect?: string; below?: number; from?: number }
export interface RouteDef { pattern: string; url: string; area: string; tabBar: boolean; redirect?: boolean; featureDirs: string[]; also?: RouteVisit[]; opens?: RouteOpen[]; /** why no menu, select or popover opens on this page (the audit has nothing to open) */ noOpens?: string }

/** Whether an `opens` entry applies at a width (`below`: narrower than, `from`: at least). */
export function opensAt(open: RouteOpen, widthPx: number): boolean {
  return (open.below === undefined || widthPx < open.below) && (open.from === undefined || widthPx >= open.from)
}

/** The tab bar is a phone element (`md:hidden`): it shows below 768 px on the pages that do not bring their own chrome. */
export function expectTabBar(route: RouteDef, widthPx: number): boolean {
  return route.tabBar && widthPx < 768
}

export function checkTabBar(route: RouteDef, widthPx: number, bar: { present: boolean; visible: boolean }): Violation[] {
  const want = expectTabBar(route, widthPx)
  if (want && !bar.visible) return [{ rule: 'tab-bar', detail: bar.present ? 'the bottom tab bar is in the page but not visible' : 'the bottom tab bar is missing' }]
  if (!want && route.tabBar === false && bar.visible) return [{ rule: 'tab-bar', detail: 'the bottom tab bar shows on a page that brings its own chrome' }]
  return []
}

export function ignoredConsole(text: string): boolean {
  return CONSOLE_IGNORE.some((i) => i.pattern.test(text))
}

export const caseId = (route: string, size: string, theme: string, rule: string) => `${route} | ${size} | ${theme} | ${rule}`

/**
 * A known failure: one route, size, theme and rule, with how many violations are accepted (`count`). It is reported,
 * not failed on; more violations than `count` fail; fewer (or none) make the entry stale and fail until it is lowered
 * or removed, so a fix ticket must update this file (the ratchet).
 */
export interface Known { route: string; size: string; theme: string; rule: Rule; count: number; reason: string; ticket?: number }

export interface Judged { failures: string[]; known: string[]; stale: string[] }

export function judge(results: Result[], known: Known[]): Judged {
  const failures: string[] = []
  const knownHits: string[] = []
  const stale: string[] = []
  const byCase = new Map<string, Known>(known.map((k) => [caseId(k.route, k.size, k.theme, k.rule), k]))
  const seen = new Set<string>()
  const visited = new Set(results.map((r) => `${r.route} | ${r.size} | ${r.theme}`))
  for (const r of results) {
    for (const rule of RULES) {
      const vs = r.violations.filter((v) => v.rule === rule)
      const id = caseId(r.route, r.size, r.theme, rule)
      const k = byCase.get(id)
      if (k) seen.add(id)
      if (vs.length === 0) continue
      const allowed = k?.count ?? 0
      vs.forEach((v, i) => {
        const line = `${id}: ${v.detail}`
        // the first `allowed` are the known ones; the rest are new
        if (i < allowed) knownHits.push(line)
        else failures.push(k ? `${line} (new: ${vs.length} violations, ${allowed} known)` : line)
      })
    }
  }
  for (const k of known) {
    const id = caseId(k.route, k.size, k.theme, k.rule)
    if (!seen.has(id) || !visited.has(`${k.route} | ${k.size} | ${k.theme}`)) continue
    const now = results.find((r) => r.route === k.route && r.size === k.size && r.theme === k.theme)!.violations.filter((v) => v.rule === k.rule).length
    if (now === 0) stale.push(`${id} no longer fails: remove it from phone-audit-known.json (${k.reason})`)
    else if (now < k.count) stale.push(`${id} has ${now} violation(s), fewer than the ${k.count} known: lower its count in phone-audit-known.json (${k.reason})`)
  }
  return { failures, known: knownHits, stale }
}

export function failuresByArea(results: Result[]): Record<string, number> {
  const out: Record<string, number> = {}
  for (const r of results) out[r.area] = (out[r.area] ?? 0) + r.violations.length
  return out
}

export const slug = (route: string) => (route.replace(/\*/g, 'star').replace(/[^a-zA-Z0-9]+/g, '-').replace(/^-|-$/g, '') || 'home')

export function loadRoutes(dir = HERE): RouteDef[] {
  const raw = JSON.parse(fs.readFileSync(path.join(dir, 'phone-routes.json'), 'utf8')) as { routes: RouteDef[] }
  return raw.routes
}
export function loadKnown(dir = HERE): Known[] {
  const file = path.join(dir, 'phone-audit-known.json')
  return fs.existsSync(file) ? (JSON.parse(fs.readFileSync(file, 'utf8')) as { known: Known[] }).known : []
}
