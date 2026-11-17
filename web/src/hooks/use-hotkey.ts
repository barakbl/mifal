import { useEffect, useRef } from 'react'

export const IS_MAC =
  typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/i.test(navigator.platform || navigator.userAgent)
/** Display label for the primary modifier. */
export const MOD_LABEL = IS_MAC ? '⌘' : 'Ctrl'

export interface HotkeyOptions {
  /** fire even when focus is in an input/textarea/contenteditable (default false; mod-combos are still blocked unless true) */
  allowInInput?: boolean
  enabled?: boolean
  preventDefault?: boolean
}

function isEditable(t: EventTarget | null) {
  const el = t as HTMLElement | null
  if (!el || !el.tagName) return false
  return el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)
}

/**
 * Global keyboard shortcut. `combo` like "mod+k", "mod+shift+s", "shift+1", "?", "delete".
 * `mod` = Cmd on macOS, Ctrl elsewhere. Modifiers not listed must NOT be pressed
 * (except shift for single-character combos such as "?").
 */
export function useHotkey(combo: string, handler: (e: KeyboardEvent) => void, opts: HotkeyOptions = {}) {
  const { allowInInput = false, enabled = true, preventDefault = true } = opts
  const ref = useRef(handler)
  useEffect(() => {
    ref.current = handler
  })

  useEffect(() => {
    if (!enabled) return
    const parts = combo.toLowerCase().split('+')
    const key = parts[parts.length - 1]
    const mods = new Set(parts.slice(0, -1))
    const wantMod = mods.has('mod')
    const wantShift = mods.has('shift')
    const wantAlt = mods.has('alt')

    const onKey = (e: KeyboardEvent) => {
      const modDown = IS_MAC ? e.metaKey : e.ctrlKey
      if (wantMod !== modDown) return
      if (!IS_MAC && e.metaKey) return
      if (IS_MAC && e.ctrlKey) return
      if (wantAlt !== e.altKey) return
      if (key.length > 1 || mods.size > 0) {
        if (wantShift !== e.shiftKey) return
      }
      const pressed = e.key.toLowerCase()
      const code = e.code?.toLowerCase()
      const match = pressed === key || (key.length === 1 && /[0-9]/.test(key) && code === `digit${key}`)
      if (!match) return
      if (!allowInInput && isEditable(e.target)) return
      if (preventDefault) e.preventDefault()
      ref.current(e)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [combo, allowInInput, enabled, preventDefault])
}
