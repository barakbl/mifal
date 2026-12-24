// The layout rules of the phone audit (docs/phone-audit.md, #1375), shared with Design Studio (#1377).
// Plain JavaScript on purpose: `measureLayout` and `measurePopups` run inside the page (page.evaluate), so they
// import nothing. The Playwright audit (web/e2e/phone-audit-rules.ts) imports this file; the Python package reads it
// (mifal.layout_rules) and runs the same functions in the studio's browser. Edit the rules here only.

/** Selector of the controls the layout rules look at. */
export const CONTROL_SELECTOR = 'a[href], button, input:not([type="hidden"]), select, textarea, summary, [role="button"], [role="tab"], [role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"], [role="switch"], [role="checkbox"], [role="radio"], [role="option"]'

/** Selector of open popups (menus, selects, popovers, tooltips) for the `popup-outside` rule. */
export const POPUP_SELECTOR = '[role="menu"], [role="listbox"], [data-slot="popover-content"], [data-slot="dropdown-menu-content"], [data-slot="select-content"], [data-slot="context-menu-content"], [data-slot="tooltip-content"], [data-slot="sheet-content"], [role="dialog"][data-slot="drawer-content"]'

/** The popups that sit in the middle of the screen (sheets, drawers and menus hang on an edge or on their button): `popup-off-center` applies to these only. */
export const CENTRED_POPUP_SELECTOR = '[data-slot="dialog-content"], [data-slot="alert-dialog-content"]'

/** What the layout rules never look at: a native checkbox or radio inside a label that is the target. The audit and Design Studio both pass it as `allow`. */
export const LAYOUT_ALLOW = 'input[type="checkbox"], input[type="radio"]'

/**
 * Runs in the page: the layout rules of the iPhone sizes in one pass (`off-center`, `overlap`, `safe-area`). Everything
 * uses the visible rectangle of an element (clipped by every ancestor that is not `overflow: visible`) and skips what the
 * user cannot see: hidden, `inert`, transparent, `sr-only`. `allow` = TARGET_ALLOW selectors; `controlSel` = CONTROL_SELECTOR.
 */
export function measureLayout([allow, controlSel, scope]) {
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
    for (let p = el.parentElement; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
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

  // pinned to the bottom of the screen: fixed, or sticky with a `bottom` offset (a save bar), and not inside a scroller of its own.
  // A sticky element with only a `top` offset (a side nav) lies in the flow until it sticks, so the bottom strip does not apply to it.
  const pinnedBottom = (el) => {
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      const cs = getComputedStyle(e)
      if (cs.position === 'fixed' || (cs.position === 'sticky' && cs.bottom !== 'auto')) return true
      // inside a scroller of its own (the list of a sheet): the control reaches the clear area by scrolling, whose padding keeps it off the strip
      if (e !== el && (cs.overflowY === 'auto' || cs.overflowY === 'scroll') && e.scrollHeight > e.clientHeight + 1) return false
    }
    return false
  }
  const controls = [...document.querySelectorAll (controlSel)].filter((el) => !scope || el.closest(scope))
  const live = []
  for (const el of controls) {
    if (!usable(el)) continue
    const rect = visibleRect(el)
    if (rect) live.push({ el, rect, layer: layerOf(el), pinned: pinnedBottom(el) })
  }

  // ---- off-center: the visible text or icon sits 4 px or more off the middle of its box or its row ----
  const centreSel = `${controlSel}, [data-hint], [data-slot="badge"], [data-center], span[class*="rounded-full"]`
  const seenCentre = new Set ()
  for (const el of document.querySelectorAll (centreSel)) {
    if (!usable(el) || el.closest('[data-multi-row]')) continue
    if (scope && !el.closest(scope)) continue
    const box = visibleRect(el)
    if (!box || box.bottom - box.top > 120) continue
    // half out of a scroller (the end of a list that scrolls): its visible part has no middle of its own
    const whole = el.getBoundingClientRect()
    if (box.bottom - box.top < whole.height - 1 || box.right - box.left < whole.width - 1) continue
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
    for (const { el, rect, layer, pinned } of live) {
      if (rect.bottom <= 0 || rect.right <= 0 || rect.top >= VH || rect.left >= VW) continue
      const firstScreen = rect.top < VH
      if (layer === 'flow' && !firstScreen) continue
      const sides = []
      if (rect.right > VW - safe.right + 1) sides.push(`right (${Math.round(rect.right)} > ${Math.round(VW - safe.right)})`)
      if (rect.left < safe.left - 1) sides.push('left')
      if (rect.top < safe.top - 1) sides.push(`top (${Math.round(rect.top)} < ${safe.top})`)
      if (pinned && rect.bottom > VH - safe.bottom + 1) sides.push(`bottom (${Math.round(rect.bottom)} > ${Math.round(VH - safe.bottom)})`)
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
export function measurePopups([popupSel, trigger, centredSel, safe]) {
  const vv = window.visualViewport
  const left = vv?.offsetLeft ?? 0
  const top = vv?.offsetTop ?? 0
  const right = left + (vv?.width ?? window.innerWidth)
  const bottom = top + (vv?.height ?? window.innerHeight)
  const out = []
  for (const el of document.querySelectorAll (popupSel)) {
    const cs = getComputedStyle(el)
    const r0 = el.getBoundingClientRect()
    if (cs.display === 'none' || cs.visibility === 'hidden' || r0.width === 0 || r0.height === 0) continue
    // a list inside a popup that scrolls (a select with many items) shows only what its popup shows: use the visible part
    let r = { left: r0.left, top: r0.top, right: r0.right, bottom: r0.bottom, width: r0.width, height: r0.height }
    for (let p = el.parentElement; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      // only a wrapper that is part of a popup clips it: a page wrapper with overflow hidden must not hide a popup that is cut off
      if (!p.closest(popupSel)) continue
      const pcs = getComputedStyle(p)
      if (pcs.overflowX === 'visible' && pcs.overflowY === 'visible') continue
      const pr = p.getBoundingClientRect()
      const l = pcs.overflowX !== 'visible' ? Math.max(r.left, pr.left) : r.left
      const rt = pcs.overflowX !== 'visible' ? Math.min(r.right, pr.right) : r.right
      const t = pcs.overflowY !== 'visible' ? Math.max(r.top, pr.top) : r.top
      const b = pcs.overflowY !== 'visible' ? Math.min(r.bottom, pr.bottom) : r.bottom
      r = { left: l, right: rt, top: t, bottom: b, width: rt - l, height: b - t }
    }
    if (r.width <= 0 || r.height <= 0) continue
    const tag = el.getAttribute('role') ?? el.getAttribute('data-slot') ?? el.tagName.toLowerCase()
    // a dialog sits in the middle: its middle is the middle of the screen or of the screen without the safe-area strips (4 px of slack)
    if (centredSel && el.matches(centredSel)) {
      const mid = (r.left + r.right) / 2
      const inScreen = (left + right) / 2
      const inSafe = (left + (safe?.left ?? 0) + right - (safe?.right ?? 0)) / 2
      if (Math.abs(mid - inScreen) > 4 && Math.abs(mid - inSafe) > 4) {
        out.push({ rule: 'popup-off-center', key: `${trigger}:${tag}`, detail: `the ${tag} of ${trigger} is not in the middle: its middle is at x ${Math.round(mid)}, the screen's at ${Math.round(inScreen)}${safe && (safe.left || safe.right) ? ` (${Math.round(inSafe)} without the safe area)` : ''}` })
      }
    }
    if (r.left >= left - 1 && r.top >= top - 1 && r.right <= right + 1 && r.bottom <= bottom + 1) continue
    out.push({ rule: 'popup-outside', key: `${trigger}:${tag}`, detail: `the ${tag} of ${trigger} is outside the screen: x ${Math.round(r.left)}-${Math.round(r.right)}, y ${Math.round(r.top)}-${Math.round(r.bottom)} in ${Math.round(right - left)} x ${Math.round(bottom - top)}` })
  }
  return out
}
