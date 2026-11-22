import { useEffect, useLayoutEffect, useRef } from 'react'
import { isTypingTarget } from './lib'

export interface InboxKeyHandlers { next: () => void; prev: () => void; approve: () => void; reject: () => void; edit: () => void }

/**
 * `j`/`k` move, `a` approves, `x` rejects, `e` edits. Never while typing, with a modifier, or while a popup
 * (select list, dialog) is open, since those use letters for their own type-ahead.
 */
export function useInboxKeys(handlers: InboxKeyHandlers, enabled = true) {
  const ref = useRef(handlers)
  // layout effect: the handlers see a selection made by the previous click even when a key follows right away
  useLayoutEffect(() => { ref.current = handlers })
  useEffect(() => {
    if (!enabled) return
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || e.repeat) return
      if (isTypingTarget(e.target)) return
      if (document.querySelector('[role="listbox"], [role="dialog"], [role="alertdialog"], [role="menu"]')) return
      const h = ref.current
      const run = (fn: () => void) => { e.preventDefault(); fn() }
      switch (e.key) {
        case 'j': return run(h.next)
        case 'k': return run(h.prev)
        case 'a': return run(h.approve)
        case 'x': return run(h.reject)
        case 'e': return run(h.edit)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [enabled])
}
