// The phone audit's rules (docs/phone-audit.md). `measure*` run inside the page (page.evaluate: self-contained, no
// imports); the rest is plain logic (the allowlist, the ratchet, report shapes) that vitest covers.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))

export const SIZES = [
  { name: '360', width: 360, height: 780, touch: true },
  { name: '390', width: 390, height: 844, touch: true }, // iPhone 13
  { name: '768', width: 768, height: 1024, touch: false }, // tablet portrait (no 44 px rule: the desktop layout starts here): 768 px is `md`, so the tab bar is gone and the desktop header shows
] as const
export const THEMES = ['light', 'dark'] as const
export type SizeName = (typeof SIZES)[number]['name']
export type Theme = (typeof THEMES)[number]
export type Rule = 'sideways-scroll' | 'touch-target' | 'clipped-text' | 'tab-bar' | 'console-error' | 'load'
export const RULES: Rule[] = ['sideways-scroll', 'touch-target', 'clipped-text', 'tab-bar', 'console-error', 'load']

export interface Violation { rule: Rule; detail: string }
export interface Result { route: string; url: string; area: string; size: SizeName; theme: Theme; violations: Violation[]; screenshot: string }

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
  { selector: 'input[type="checkbox"], input[type="radio"]', reason: 'a native control inside a label that is 44 px tall (the label is the target)' },
]

export interface Measured { rule: Rule; detail: string; key: string }

/**
 * Runs in the page: sideways scroll of the document, naming the widest elements. A page can also hide its overflow
 * (an ancestor with `overflow: hidden` cuts the content at the screen edge): those elements are named too, unless they
 * sit in a scroller on purpose (`overflow-x: auto | scroll`) or are parked off screen (closed sheets, `inert`, hidden).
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

/** Runs in the page: visible controls under 44 x 44 px. `allow` = TARGET_ALLOW selectors. */
export function measureTargets(allow: string[]): Measured[] {
  const sel = 'a[href], button, input:not([type="hidden"]), select, textarea, [role="button"], [role="tab"], [role="switch"], [role="menuitem"], [role="checkbox"], [data-hint]'
  const out: Measured[] = []
  const seen = new Set<string>()
  for (const el of document.querySelectorAll<HTMLElement>(sel)) {
    if (allow.some((a) => el.matches(a) || el.closest(a))) continue
    const cs = getComputedStyle(el)
    if (cs.visibility === 'hidden' || cs.display === 'none' || cs.pointerEvents === 'none') continue
    if ((el as HTMLButtonElement).disabled) continue
    const r = el.getBoundingClientRect()
    if (r.width === 0 || r.height === 0) continue
    // inside a clipped scroller and out of view: not tappable now
    if (r.bottom < 0 || r.right < 0) continue
    // a link inside running text is covered by the touch-target ticket (#732); only block-level controls are measured here
    if (r.width >= 44 && r.height >= 44) continue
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
export function measureClipped(): Measured[] {
  const out: Measured[] = []
  const seen = new Set<string>()
  for (const el of document.body.querySelectorAll<HTMLElement>('*')) {
    const cs = getComputedStyle(el)
    if (cs.display === 'none' || cs.visibility === 'hidden') continue
    const hiddenX = cs.overflowX === 'hidden' || cs.overflowX === 'clip'
    const hiddenY = cs.overflowY === 'hidden' || cs.overflowY === 'clip'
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

export interface RouteDef { pattern: string; url: string; area: string; tabBar: boolean; redirect?: boolean; featureDirs: string[] }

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

/** A known failure: it is reported, not failed on, and must be removed when it stops (the ratchet). */
export interface Known { route: string; size: string; theme: string; rule: Rule; reason: string; ticket?: number }

export interface Judged { failures: string[]; known: string[]; stale: string[] }

/**
 * The ratchet: a violation that is not in `known` fails; a known entry that did not happen (and whose page was
 * visited) fails as stale ("remove it"); a known one that did happen is only reported. `*` matches any size or theme.
 */
export function judge(results: Result[], known: Known[]): Judged {
  const hit = new Set<number>()
  const failures: string[] = []
  const knownHits: string[] = []
  for (const r of results) {
    for (const v of r.violations) {
      const idx = known.findIndex((k) => k.route === r.route && k.rule === v.rule && (k.size === '*' || k.size === r.size) && (k.theme === '*' || k.theme === r.theme))
      const line = `${caseId(r.route, r.size, r.theme, v.rule)}: ${v.detail}`
      if (idx >= 0) { hit.add(idx); knownHits.push(line) } else failures.push(line)
    }
  }
  const visited = new Set(results.map((r) => `${r.route}|${r.size}|${r.theme}`))
  const stale = known
    .map((k, i) => ({ k, i }))
    .filter(({ k, i }) => !hit.has(i) && [...visited].some((v) => {
      const [route, size, theme] = v.split('|')
      return route === k.route && (k.size === '*' || k.size === size) && (k.theme === '*' || k.theme === theme)
    }))
    .map(({ k }) => `${caseId(k.route, k.size, k.theme, k.rule)} no longer fails: remove it from phone-audit-known.json (${k.reason})`)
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
