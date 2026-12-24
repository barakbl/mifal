// Touch-target audit (#732): every visible tappable control is at least 44 x 44 px on a coarse pointer, either by its
// own box or by a hit area (a pseudo-element, a wrapping label) that answers a tap on a centred 44 x 44 square.
import type { Page } from '@playwright/test'

export const MIN_TARGET = 44

export interface SmallTarget {
  tag: string
  name: string
  testid: string | null
  width: number
  height: number
}

/** Exceptions, kept short and explained. `selector` is matched with `Element.matches`. */
export const ALLOWLIST: { selector: string; reason: string }[] = [
  { selector: '.react-flow__handle', reason: 'canvas connection handles are not tapped on a phone (the editor is read-only there)' },
  { selector: 'input[type="file"]', reason: 'a hidden file input; its visible button is audited' },
  { selector: '[data-hint]', reason: 'a Hint around plain text (#1375): its 44 px area is an invisible ::after, which a parent with overflow: hidden (a truncated title) clips to its own height, as the old 44 px box was; the hint only repeats text that is on the page' },
  { selector: 'table[data-touch="dense"] tbody td a, table[data-touch="dense"] tbody td button', reason: 'a dense table that opts in with data-touch="dense": the row itself is the 44 px target' },
]

/** Visible controls whose tap target is smaller than 44 x 44 px. */
export async function collectSmallTargets(page: Page): Promise<SmallTarget[]> {
  return page.evaluate(
    ({ min, allow }) => {
      const sel = 'a[href], button, [role="button"], [role="tab"], [role="radio"], [role="switch"], [role="checkbox"], [role="menuitem"], summary, select, input:not([type="hidden"])'
      const out: { tag: string; name: string; testid: string | null; width: number; height: number }[] = []
      const vw = document.documentElement.clientWidth
      const vh = window.innerHeight
      for (const el of Array.from(document.querySelectorAll<HTMLElement>(sel))) {
        if ((el as HTMLButtonElement).disabled || el.closest('[aria-hidden="true"], [inert]')) continue
        if (allow.some((a) => el.matches(a))) continue
        // a Hint (data-hint) or another control inside a control is part of that target, which is measured itself
        {
          const outer = el.parentElement?.closest(sel)
          // a Hint wrapper (data-hint) around a control is not its target: the control is measured itself
          if (outer && !outer.hasAttribute('data-hint')) continue
        }
        const style = getComputedStyle(el)
        if (style.visibility === 'hidden' || style.display === 'none' || style.pointerEvents === 'none') continue
        const r = el.getBoundingClientRect()
        if (r.width === 0 || r.height === 0) continue
        // an input inside (or labelled by) a label: the label is the target
        const isBox = el instanceof HTMLInputElement && ['checkbox', 'radio'].includes(el.type)
        const label = isBox || el.getAttribute('role') === 'switch' || el.getAttribute('role') === 'checkbox' ? el.closest('label') ?? (el as HTMLInputElement).labels?.[0] ?? null : null
        if (label) {
          const lr = label.getBoundingClientRect()
          if (lr.height >= min && lr.width >= min) continue
        }
        if (r.width >= min - 0.5 && r.height >= min - 0.5) continue
        // a hit area: the corners and centre of a 44 x 44 square around the control all land on it. Scroll it into view
        // first: elementFromPoint only sees the viewport.
        el.scrollIntoView({ block: 'center', inline: 'center' })
        const r2 = el.getBoundingClientRect()
        const cx = r2.left + r2.width / 2
        const cy = r2.top + r2.height / 2
        const pts = [[0, 0], [-1, -1], [1, -1], [-1, 1], [1, 1]].map(([dx, dy]) => [cx + dx * (min / 2 - 2), cy + dy * (min / 2 - 2)])
        const hit = pts.every(([x, y]) => {
          if (x < 0 || y < 0 || x >= vw || y >= vh) return true // the square leaves the screen: nothing to hit there
          const at = document.elementFromPoint(x, y)
          return !!at && (at === el || el.contains(at) || (!!label && label.contains(at)))
        })
        if (hit) continue
        out.push({
          tag: el.tagName.toLowerCase(),
          name: (el.getAttribute('aria-label') ?? el.textContent ?? '').trim().replace(/\s+/g, ' ').slice(0, 40),
          testid: el.getAttribute('data-testid'),
          width: Math.round(r.width),
          height: Math.round(r.height),
        })
      }
      return out
    },
    { min: MIN_TARGET, allow: ALLOWLIST.map((a) => a.selector) },
  )
}
