import { useEffect, useRef, useSyncExternalStore } from 'react'

function subscribeMedia(query: string) {
  return (cb: () => void) => {
    if (typeof window === 'undefined' || !window.matchMedia) return () => {}
    const mq = window.matchMedia(query)
    mq.addEventListener('change', cb)
    return () => mq.removeEventListener('change', cb)
  }
}

export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    subscribeMedia(query),
    () => (typeof window !== 'undefined' && window.matchMedia ? window.matchMedia(query).matches : false),
    () => false,
  )
}

/** < 768px */
export const useIsMobile = () => useMediaQuery('(max-width: 767px)')
export const useReducedMotion = () => useMediaQuery('(prefers-reduced-motion: reduce)')
export const useCoarsePointer = () => useMediaQuery('(pointer: coarse)')

export const IS_MAC =
  typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/.test(navigator.platform || navigator.userAgent)
export const MOD_LABEL = IS_MAC ? '⌘' : 'Ctrl'

export interface Hotkey {
  /** KeyboardEvent.key (case-insensitive) – ignored when `code` is given */
  key?: string
  code?: string
  mod?: boolean
  shift?: boolean
  alt?: boolean
  /** fire even when typing in a field */
  allowInInput?: boolean
  handler: (e: KeyboardEvent) => void
}

export function isEditableTarget(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null
  if (!el || !el.tagName) return false
  return el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable
}

function insideOverlay(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null
  return !!el?.closest?.('[role="dialog"],[role="alertdialog"],[role="menu"],[role="listbox"],[cmdk-root]')
}

/** Global key bindings; handlers are read through a ref so callers don't need to memoize. */
export function useHotkeys(keys: Hotkey[]) {
  const ref = useRef(keys)
  ref.current = keys
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing) return
      const mod = e.metaKey || e.ctrlKey
      const editable = isEditableTarget(e.target)
      const overlay = insideOverlay(e.target)
      for (const k of ref.current) {
        if (!!k.mod !== mod) continue
        if (k.shift !== undefined ? k.shift !== e.shiftKey : false) continue
        if (!!k.alt !== e.altKey) continue
        if (k.code ? e.code !== k.code : (k.key ?? '').toLowerCase() !== e.key.toLowerCase()) continue
        if ((editable && !k.allowInInput) || (overlay && !k.allowInInput)) continue
        if (overlay && !k.mod) continue
        e.preventDefault()
        k.handler(e)
        return
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}

export function formatRelative(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return ''
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return ''
  const s = Math.max(0, Math.round((now - t) / 1000))
  if (s < 10) return 'just now'
  if (s < 60) return `${s}s ago`
  const m = Math.round(s / 60)
  if (m < 60) return `${m}m ago`
  const h = Math.round(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.round(h / 24)}d ago`
}
