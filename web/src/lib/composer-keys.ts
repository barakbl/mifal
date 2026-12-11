import type { KeyboardEvent } from 'react'
import { useCoarsePointer } from '@/lib/media'

/**
 * One key behaviour for every chat composer.
 * - touch (coarse pointer): Return is a new line; only the Send button sends
 * - fine pointer: Enter sends, Shift+Enter is a new line, IME composition is ignored
 * - Cmd/Ctrl+Enter sends on both
 */
export function useComposerKeys(send: () => void) {
  const coarse = useCoarsePointer()
  return {
    coarse,
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      if (e.key !== 'Enter' || e.nativeEvent.isComposing) return
      if (e.metaKey || e.ctrlKey) {
        e.preventDefault()
        send()
        return
      }
      if (coarse || e.shiftKey) return
      e.preventDefault()
      send()
    },
  }
}
