import { toast } from 'sonner'

/** How long an Undo toast stays: longer on a touch screen, where the person may need a moment to find the button. */
export function undoDuration(): number {
  const touch = typeof window !== 'undefined' && !!window.matchMedia && (window.matchMedia('(pointer: coarse)').matches || window.matchMedia('(max-width: 767px)').matches)
  return touch ? 10_000 : 6_000
}

/** A toast with an Undo action (at least 8 s on touch devices). */
export function undoToast(message: string, onUndo: () => void) {
  return toast(message, { duration: undoDuration(), action: { label: 'Undo', onClick: onUndo } })
}
