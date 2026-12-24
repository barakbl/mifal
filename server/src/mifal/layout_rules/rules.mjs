// The layout rules of the phone audit (docs/phone-audit.md, #1375), shared with Design Studio (#1377).
// Plain JavaScript on purpose: `measureLayout` and `measurePopups` run inside the page (page.evaluate), so they
// import nothing. The Playwright audit (web/e2e/phone-audit-rules.ts) imports this file; the Python package reads it
// (mifal.layout_rules) and runs the same functions in the studio's browser. Edit the rules here only.

/** Selector of the controls the layout rules look at. */
export const CONTROL_SELECTOR = 'a[href], button, input:not([type="hidden"]), select, textarea, summary, [role="button"], [role="tab"], [role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"], [role="switch"], [role="checkbox"], [role="radio"], [role="option"]'

/** Selector of open popups (menus, selects, popovers, tooltips) for the `popup-outside` rule. */
export const POPUP_SELECTOR = '[role="menu"], [role="listbox"], [data-slot="popover-content"], [data-slot="dropdown-menu-content"], [data-slot="select-content"], [data-slot="context-menu-content"], [data-slot="tooltip-content"], [data-slot="sheet-content"], [role="dialog"][data-slot="drawer-content"]'

/** What the layout rules never look at: a native checkbox or radio inside a label that is the target. The audit and Design Studio both pass it as `allow`. */
export const LAYOUT_ALLOW = 'input[type="checkbox"], input[type="radio"]'

/**
 * Runs in the page: the layout rules of the iPhone sizes in one pass (`off-center`, `overlap`, `safe-area`). Everything
 * uses the visible rectangle of an element (clipped by every ancestor that is not `overflow: visible`) and skips what the
 * user cannot see: hidden, `inert`, transparent, `sr-only`. `allow` = TARGET_ALLOW selectors; `controlSel` = CONTROL_SELECTOR.
 */
export function measureLayout([allow, controlSel]) {
  const out = []
  const vv = window.visualViewport
  const VW = vv?.width ?? window.innerWidth
  const VH = vv?.height ?? window.innerHeight

  const name = (el) => {
    const label = (el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 30)
    const tid = el.getAttribute('data-testid')
    return `${el.tagName.toLowerCase()}${tid ? `[data-testid=${tid}]` : ''} "${label}"`
  }
  const isSrOnly = (el) => {
    if (el.closest('.sr-only')) return true
    const r = el.getBoundingClientRect()
    const cs = getComputedStyle(el)
    return r.width <= 1 && r.height <= 1 && cs.overflow !== 'visible'
  }
  const usable = (el) => {
    if (el.closest('[inert], [hidden], [data-phone-audit="skip"]') || allow.some((a) => el.closest(a))) return false
    for (let e = el; e; e = e.parentElement) {
      const cs = getComputedStyle(e)
      if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) return false
      // visually hidden on purpose (a library's hidden form input): clipped to nothing
      if (cs.clip.replace(/\s/g, '') === 'rect(0px,0px,0px,0px)' || /inset\((50|100)%/.test(cs.clipPath)) return false
    }
    if (el.closest('[aria-hidden="true"]') && el.getAttribute('tabindex') === '-1') return false
    return !isSrOnly(el)
  }
  const visibleRect = (el, base) => {
    const r0 = base ?? el.getBoundingClientRect()
    let r = { left: r0.left, top: r0.top, right: r0.right, bottom: r0.bottom }
    for (let p = el.parentElement; p && p !== document.documentElement; p = p.parentElement) {
      const cs = getComputedStyle(p)
      const clipX = cs.overflowX !== 'visible'
      const clipY = cs.overflowY !== 'visible'
      if (!clipX && !clipY) continue
      const pr = p.getBoundingClientRect()
      r = { left: clipX ? Math.max(r.left, pr.left) : r.left, right: clipX ? Math.min(r.right, pr.right) : r.right, top: clipY ? Math.max(r.top, pr.top) : r.top, bottom: clipY ? Math.min(r.bottom, pr.bottom) : r.bottom }
    }
    return r.right - r.left > 0.5 && r.bottom - r.top > 0.5 ? r : null
  }
  const layerOf = (el) => {
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      const pos = getComputedStyle(e).position
      if (pos === 'fixed' || pos === 'sticky') return 'fixed'
    }
    return 'flow'
  }

  const controls = [...document.querySelectorAll (controlSel)]
  const live = []
  for (const el of controls) {
    if (!usable(el)) continue
    const rect = visibleRect(el)
    if (rect) live.push({ el, rect, layer: layerOf(el) })
  }

  // ---- off-center: the visible text or icon sits 4 px or more off the middle of its box or its row ----
  const centreSel = `${controlSel}, [data-hint], [data-slot="badge"], [data-center], span[class*="rounded-full"]`
  const seenCentre = new Set ()
  for (const el of document.querySelectorAll (centreSel)) {
    if (!usable(el) || el.closest('[data-multi-row]')) continue
    const box = visibleRect(el)
    if (!box || box.bottom - box.top > 120) continue
    const texts = []
    const icons = []
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!(n.textContent ?? '').trim()) continue
      const host = n.parentElement
      if (!host || !usable(host)) continue
      const range = document.createRange()
      range.selectNodeContents(n)
      for (const rr of range.getClientRects()) if (rr.width > 0 && rr.height > 0) texts.push({ left: rr.left, top: rr.top, right: rr.right, bottom: rr.bottom })
    }
    for (const svg of el.querySelectorAll ('svg')) {
      if (!usable(svg)) continue
      // an icon in a round or square badge (its only content) counts as the badge
      let holder = svg
      while (holder.parentElement && holder.parentElement !== el && holder.parentElement.children.length === 1 && !(holder.parentElement.textContent ?? '').trim()) holder = holder.parentElement
      const rr = holder.getBoundingClientRect()
      if (rr.width > 0 && rr.height > 0) icons.push({ left: rr.left, top: rr.top, right: rr.right, bottom: rr.bottom })
    }
    if (texts.length === 0 && icons.length === 0) continue
    // more than one line of text (a card, a paragraph) has no single middle
    const lines = new Set(texts.map((t) => Math.round(t.top / 4)))
    if (lines.size > 1 && new Set(texts.map((t) => Math.round((t.top + t.bottom) / 2 / 6))).size > 1) continue
    const union = (rs) => ({ left: Math.min(...rs.map((r) => r.left)), top: Math.min(...rs.map((r) => r.top)), right: Math.max(...rs.map((r) => r.right)), bottom: Math.max(...rs.map((r) => r.bottom)) })
    const mid = (r) => (r.top + r.bottom) / 2
    const content = union([...texts, ...icons])
    const boxMid = mid(box)
    let off = Math.abs(mid(content) - boxMid)
    let what = 'box'
    // a label beside an icon (same row): compare the text with the icon
    if (texts.length > 0 && icons.length > 0) {
      const t = union(texts)
      const beside = icons.filter((i) => i.top < t.bottom && i.bottom > t.top)
      if (beside.length > 0) {
        const rowOff = Math.abs(mid(t) - mid(union(beside)))
        if (rowOff > off) { off = rowOff; what = 'icon row' }
      }
    }
    if (off < 4) continue
    const key = name(el)
    if (seenCentre.has(key)) continue
    seenCentre.add(key)
    out.push({ rule: 'off-center', key, detail: `${key}: the visible ${texts.length > 0 ? 'text' : 'icon'} is ${off.toFixed(1)} px off the middle of its ${what}` })
  }

  // ---- overlap: two controls, neither inside the other, overlap by more than 3 px in both directions ----
  for (let i = 0; i < live.length; i++) {
    for (let j = i + 1; j < live.length; j++) {
      const a = live[i]
      const b = live[j]
      if (a.layer !== b.layer) continue
      if (a.el.contains(b.el) || b.el.contains(a.el)) continue
      // a control laid over its card on purpose (the card's menu button); it takes the tap, the card keeps the rest
      if (a.el.closest('[data-overlay-control]') || b.el.closest('[data-overlay-control]')) continue
      const ix = Math.min(a.rect.right, b.rect.right) - Math.max(a.rect.left, b.rect.left)
      const iy = Math.min(a.rect.bottom, b.rect.bottom) - Math.max(a.rect.top, b.rect.top)
      if (ix <= 3 || iy <= 3) continue
      out.push({ rule: 'overlap', key: `${name(a.el)}|${name(b.el)}`, detail: `${name(a.el)} and ${name(b.el)} overlap by ${Math.round(ix)} x ${Math.round(iy)} px` })
    }
  }

  // ---- safe-area: nothing in the fixed or sticky parts or the first screen lies in the reserved strips ----
  const root = getComputedStyle(document.documentElement)
  const inset = (k) => parseFloat(root.getPropertyValue(`--safe-${k}`)) || 0
  const safe = { top: inset('top'), right: inset('right'), bottom: inset('bottom'), left: inset('left') }
  if (safe.top + safe.right + safe.bottom + safe.left > 0) {
    const seenSafe = new Set ()
    for (const { el, rect, layer } of live) {
      if (rect.bottom <= 0 || rect.right <= 0 || rect.top >= VH || rect.left >= VW) continue
      const firstScreen = rect.top < VH
      if (layer === 'flow' && !firstScreen) continue
      const sides = []
      if (rect.right > VW - safe.right + 1) sides.push(`right (${Math.round(rect.right)} > ${Math.round(VW - safe.right)})`)
      if (rect.left < safe.left - 1) sides.push('left')
      if (rect.top < safe.top - 1) sides.push(`top (${Math.round(rect.top)} < ${safe.top})`)
      if (layer === 'fixed' && rect.bottom > VH - safe.bottom + 1) sides.push(`bottom (${Math.round(rect.bottom)} > ${Math.round(VH - safe.bottom)})`)
      if (sides.length === 0) continue
      const key = name(el)
      if (seenSafe.has(key)) continue
      seenSafe.add(key)
      out.push({ rule: 'safe-area', key, detail: `${key} lies in the reserved safe area: ${sides.join(', ')}` })
    }
  }
  const cap = (rule) => {
    const mine = out.filter((m) => m.rule === rule)
    if (mine.length <= 25) return
    const extra = mine.length - 25
    for (const m of mine.slice(25)) out.splice(out.indexOf(m), 1)
    out.push({ rule, key: 'more', detail: `… and ${extra} more` })
  }
  cap('off-center'); cap('overlap'); cap('safe-area')
  return out
}

/**
 * Runs in the page: every open menu, select, popover or tooltip must lie fully inside the visible screen (`visualViewport`,
 * 1 px of slack). A popup taller than the screen scrolls inside itself, so it must not be taller than the screen.
 */
export function measurePopups([popupSel, trigger]) {
  const vv = window.visualViewport
  const left = vv?.offsetLeft ?? 0
  const top = vv?.offsetTop ?? 0
  const right = left + (vv?.width ?? window.innerWidth)
  const bottom = top + (vv?.height ?? window.innerHeight)
  const out = []
  for (const el of document.querySelectorAll (popupSel)) {
    const cs = getComputedStyle(el)
    const r = el.getBoundingClientRect()
    if (cs.display === 'none' || cs.visibility === 'hidden' || r.width === 0 || r.height === 0) continue
    if (r.left >= left - 1 && r.top >= top - 1 && r.right <= right + 1 && r.bottom <= bottom + 1) continue
    const tag = el.getAttribute('role') ?? el.getAttribute('data-slot') ?? el.tagName.toLowerCase()
    out.push({ rule: 'popup-outside', key: `${trigger}:${tag}`, detail: `the ${tag} of ${trigger} is outside the screen: x ${Math.round(r.left)}-${Math.round(r.right)}, y ${Math.round(r.top)}-${Math.round(r.bottom)} in ${Math.round(right - left)} x ${Math.round(bottom - top)}` })
  }
  return out
}
